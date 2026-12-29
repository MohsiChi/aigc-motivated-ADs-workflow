"""Two-phase local ingest. Probe declarations first, copy approved inputs by digest later."""
from __future__ import annotations

import json
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from ..media import OPTIONS, Media, _command, _pipe
from ..models import Budget, StudioError, require
from ..project import check_file, local, read_json, sha
from ..render import Render
from .artwork import compile_layer, text_layout
from .schema import Manifest, MediaItem, Scene, Sequence, Source, parse
from .timing import preflight


def document(path):
    file = Path(path).resolve()
    if not file.is_file() or file.stat().st_size > 16*1024*1024:
        raise StudioError("INVALID_SOURCE", "缺少本地清单或文件超过 16 MiB", exit_code=2, file=str(path))
    return read_json(file, external=True)


def identify(path, item: Source, tools: Media):
    if not path.is_file() or path.stat().st_size == 0:
        raise StudioError("MISSING_ASSET", "找不到素材或素材为空", asset=item.id, file=item.path)
    before = sha(path)
    if item.sha256 and before != item.sha256:
        raise StudioError("SOURCE_CHANGED", "输入摘要不符", asset=item.id, expected=item.sha256, actual=before)
    suffix = path.suffix.lower()
    if suffix == ".json":
        sidecar = document(path)
        if sidecar.get("provider") != "mock" or sidecar.get("type") not in {"keyframe_image", "video_clip"}:
            raise StudioError("INVALID_ASSET", "仅识别 V1 Mock 旁车", asset=item.id)
        info = dict(type=sidecar["type"], scene_id=sidecar.get("scene_id"))
        kind = "mock"
    elif suffix == ".mp4":
        kind = "video"
        # Force the MP4 demuxer. A renamed playlist cannot fetch files or network resources.
        probe = json.loads(_command([tools.ffprobe, "-v", "error", "-protocol_whitelist", "file",
                                    "-f", "mov", "-count_frames", "-show_entries",
                                    "stream=codec_type,width,height,codec_name,nb_read_frames,avg_frame_rate,duration",
                                    "-of", "json", str(path)]))
        streams = probe.get("streams", [])
        videos = [s for s in streams if s.get("codec_type") == "video"]
        audio = sum(s.get("codec_type") == "audio" for s in streams)
        if len(videos) != 1 or not str(videos[0].get("nb_read_frames", "")).isdigit():
            raise StudioError("BAD_SOURCE_STREAM", "需要单个可解码 MP4 视频轨", asset=item.id)
        if not int(videos[0]["nb_read_frames"]):
            raise StudioError("EMPTY_STREAM", "未解码出视频帧", asset=item.id)
        if audio and item.audio != "discard" and item.use == "render":
            raise StudioError("AUDIO_POLICY", "M2 输出静音，含音轨的输入须显式选用 discard", asset=item.id)
        info = dict(**videos[0], audio_streams=audio, audio_policy=item.audio)
    else:
        kind = "image"
        try:
            with Image.open(path, formats=["PNG", "JPEG", "WEBP", "BMP"]) as im:
                if getattr(im, "n_frames", 1) != 1 or im.width*im.height > 40_000_000:
                    raise ValueError("expected a single image of at most 40MP")
                im.load()
                width, height = ImageOps.exif_transpose(im).size
                info = dict(width=width, height=height, format=im.format, alpha="A" in im.getbands())
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError, ValueError) as exc:
            raise StudioError("INVALID_ASSET", "无法读取静态图片", exit_code=2, asset=item.id) from exc
    return MediaItem(id=item.id, source=path.name, use=item.use, sha256=before, bytes=path.stat().st_size,
                     kind=kind, info=info)


@dataclass
class Ingest:
    manifest: Manifest
    items: list[MediaItem]
    files: dict[str, Path]
    report: dict


def _time_filter(scene, spec):
    # Trim offsets are measured in display frames, after the common CFR conversion.
    return (f"setpts=PTS-STARTPTS,fps={spec.rate},trim=start_frame={scene.first_frame}:"
            f"end_frame={scene.first_frame+scene.length}")


def _require_frames(scene, count):
    if count != scene.length:
        raise StudioError("INSUFFICIENT_FOOTAGE", "指定入点后没有足够的源帧", scene=scene.id,
                          required=scene.length, actual=count, first_frame=scene.first_frame)


def _check_footage(tools, path, scene, spec):
    # Metadata frame counts alone cannot prove the length after frame-rate conversion.
    stats = _command([tools.ffmpeg, *OPTIONS, "-protocol_whitelist", "file", "-threads", "4",
                      "-f", "mov", "-i", str(path), "-map", "0:v:0", "-an", "-vf", _time_filter(scene, spec),
                      "-fps_mode", "passthrough", "-progress", "pipe:1", "-nostats", "-f", "null", "-"])
    counts = [int(row.split(b"=", 1)[1]) for row in stats.splitlines() if row.startswith(b"frame=")]
    _require_frames(scene, counts[-1] if counts else 0)


def scan(path, tools, *, manifest=None, origin=None):
    folder = Path(path).resolve().parent
    if manifest is None:
        manifest = parse(Manifest, document(path), "INVALID_MANIFEST")
    files = {a.id: local(folder, a.path) for a in manifest.assets}
    items = [identify(files[a.id], a, tools) for a in manifest.assets]
    lookup = {a.id: a for a in items}
    for a in items:
        if a.kind == "mock" and a.use == "render":
            raise StudioError("MOCK_SIDECAR", "Mock 旁车仅含描述，须提供可入镜的图片或 MP4", asset=a.id)
    # Resolve intrinsic overlay sizes in memory. Run the same geometry checks on
    # a dry run and on the immutable compiled sequence before encoding.
    layout = manifest.model_copy(deep=True)
    for s in layout.scenes:
        s.safe = s.safe or [0, 0, *layout.spec.size]
        if lookup[s.source].kind == "image" and s.first_frame:
            raise StudioError("INVALID_TRIM", "图片没有入点帧", scene=s.id)
        for layer in s.layers:
            if layer.kind == "caption":
                text_layout(layer)
                continue
            asset = lookup[layer.asset]
            if asset.kind != "image":
                raise StudioError("NOT_IMAGE", "叠层需要静态图片", asset=layer.asset)
            w, h = asset.info["width"], asset.info["height"]
            if layer.width is None:
                layer.width, layer.height = w, h
            if layer.width*h != layer.height*w:
                raise StudioError("NON_UNIFORM_SCALE", "叠层须等比缩放", layer_id=layer.id)
    preflight(layout)
    for s in layout.scenes:
        if lookup[s.source].kind == "video":
            _check_footage(tools, files[s.source], s, layout.spec)
    report = dict(schema_version=1, status="ready", title=manifest.title, format="manifest",
                  expected_frames=manifest.total, overlay_scenes=manifest.overlay_scenes,
                  assets=[a.model_dump() for a in items],
                  scenes=[dict(id=s.id, frames=[a, b], source=s.source, locked=s.locked,
                               layers=[l.id for l in s.layers]) for s, a, b in manifest.timeline()],
                  origin_sha256=sha(Path(path)), **(origin or {}))
    return Ingest(manifest, items, files, report)


def copy_source(repo, work, original, item):
    dest = repo.path(item.path)
    if dest.exists():
        return check_file(repo.root, item.path, item.sha256, item.bytes)
    tmp = work/"copy.tmp"
    shutil.copyfile(original, tmp)
    require(sha(tmp) == item.sha256, "探测后输入已变化", code="SOURCE_CHANGED", asset=item.id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp.rename(dest)
    return dest


def normalized(tools, path, item, scene, spec):
    if item.kind == "image":
        with Image.open(path) as src:
            src = ImageOps.exif_transpose(src).convert("RGBA")
        matte = Image.new("RGB", src.size, "#090e14")
        matte.paste(src, mask=src.getchannel("A"))
        if scene.fit == "cover":
            frame = ImageOps.fit(matte, spec.size, Image.Resampling.LANCZOS)
        else:
            frame = ImageOps.pad(matte, spec.size, Image.Resampling.LANCZOS, color="#090e14")
        for _ in range(scene.length):
            yield frame
        return
    w, h = spec.size
    mode = "increase" if scene.fit == "cover" else "decrease"
    fit = f"crop={w}:{h}" if scene.fit == "cover" else f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:0x090e14"
    vf = (f"{_time_filter(scene, spec)},scale={w}:{h}:force_original_aspect_ratio={mode},"
          f"{fit},setsar=1,format=rgb24")
    args = [tools.ffmpeg, *OPTIONS, "-protocol_whitelist", "file", "-threads", "4", "-f", "mov",
            "-i", str(path), "-map", "0:v:0", "-an", "-vf", vf, "-fps_mode", "passthrough",
            "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    count = 0
    with _pipe(args) as stream:
        while raw := stream.read(w*h*3):
            require(len(raw) == w*h*3, "输入视频解码不完整", file=item.source)
            count += 1
            yield Image.frombytes("RGB", spec.size, raw)
    _require_frames(scene, count)


def materialize(draft, repo, tools, stage):
    m = draft.manifest
    work = stage.parent
    files = {a.id: copy_source(repo, work, draft.files[a.id], a) for a in draft.items if a.use == "render"}
    items = {a.id: a for a in draft.items}
    render = Render(repo, tools, stage)
    scenes = []
    for s in m.scenes:
        item = items[s.source]
        frames = normalized(tools, files[item.id], item, s, m.spec)
        plate = render.plate(s.id, m.spec, frames, f"normalize:{item.sha256}")
        layers = [compile_layer(l, files, repo, work)[0] for l in s.layers]
        safe = s.safe or [0, 0, *m.spec.size]
        params = s.model_dump(exclude={"layers", "safe"})
        scenes.append(parse(Scene, dict(**params, safe=safe, layers=layers, plate=plate), "INVALID_MANIFEST"))
    project = Sequence(title=m.title, project_id="p"+uuid.uuid4().hex, scenes=scenes, spec=m.spec,
                       effects=m.effects, transitions=m.transitions, assets=draft.items, origin=draft.report,
                       expected_frames=m.total, budget=m.budget or Budget(max_encode_frames=m.total))
    preflight(project)
    return project, render.nodes
