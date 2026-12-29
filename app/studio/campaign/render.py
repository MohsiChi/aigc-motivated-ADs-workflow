"""One encoder per unique new shot, stream-copy mux, verified frame crops."""
from __future__ import annotations

import hashlib
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter

from PIL import Image

from ..media import OPTIONS, _command
from ..models import digest, require
from ..project import sha
from ..timeline.render import read_frames
from .drawing import SHOTS, VARIANTS, place
from .pixels import inspect_rgb
from .repository import segment
from .schema import spec


def still(media, movie, variant, frame):
    canvas = spec(variant)
    raw = _command([media.ffmpeg, *OPTIONS, "-threads", "4", "-i", str(movie), "-map", "0:v:0",
                    "-vf", f"select=eq(n\\,{frame})", "-frames:v", "1", "-pix_fmt", "rgb24",
                    "-f", "rawvideo", "pipe:1"])
    require(len(raw) == canvas.width*canvas.height*3, "封面来源缺帧", code="COVER_SOURCE", frame=frame)
    return Image.frombytes("RGB", canvas.size, raw)


EDIT_LAYERS = {"move_caption": {"caption"}, "change_price": {"currency", "amount", "edition"},
               "protect_square_logo": {"logo"}}


def _compose(background, layers, *, previous=None, permitted=()):
    for name, current in layers.items():
        bounds, card = previous[name] if name in permitted else current
        place(background, card, bounds)
    return hashlib.sha256(background.tobytes()).hexdigest()


def _capture(build, task, previous, expected, rolled_back):
    """Compare two assemblies of a single sampled frame. No area is ignored.

    The encoder must receive the declared layer stack. Undoing only the
    authorised sprites on the same underlay must reproduce the signed prior
    RGB frame sequence bit for bit, including pixels *inside* the old cards.
    """
    art, variant, shot = build.art, task["variant"], task["shot"]
    options = build.settings.options(variant, shot)
    permitted = EDIT_LAYERS.get(build.plan["operation"])
    art.recording = True
    try:
        for at, frame in enumerate(art.frames(variant, shot, **options)):
            require(art.underlay is not None, "缺少合成前的原始帧", code="OUTSIDE_MASK")
            layers = art.sprites(art.layout(variant, shot, at, **options))
            if permitted:
                old = previous.settings.options(variant, shot)
                old_layers = art.sprites(art.layout(variant, shot, at, **old))
                rolled_back.append(_compose(art.underlay.copy(), layers, previous=old_layers, permitted=permitted))
            expected.append(_compose(art.underlay, layers))
            art.underlay = None
            yield frame
    finally:
        art.recording, art.underlay = False, None


def _encode(repo, media, stage, build, key, task, counts, timing, previous):
    variant, shot = task["variant"], task["shot"]
    canvas = spec(variant)
    file = stage/(key+".mp4")
    expected, rolled_back = [], []
    start = perf_counter()
    frames = _capture(build, task, previous, expected, rolled_back)
    raw = media.encode(file, frames, canvas)
    counts["encode_calls"] += 1
    counts["encoded_frames"] += len(raw)
    timing["render_encode"] += perf_counter()-start
    require(len(raw) == task["frames"], "编码帧数不符", code="FRAME_COUNT")
    start = perf_counter()
    media.probe(file, canvas, len(raw))
    hashes = media.frame_hashes(file, len(raw))
    audit = inspect_rgb(media, file, build.art, variant, shot, build.settings.options(variant, shot))
    require(raw == expected, "编码输入和已声明图层不一致", code="OUTSIDE_MASK",
            variant=variant, shot=shot)
    checked = {}
    if rolled_back:
        proof = digest(rolled_back)
        for name in build.plan["consumers"][key]:
            branch, _ = name.split("/")
            old_key = previous.refs[branch][shot]
            require(previous.segments[old_key]["rendered"] == proof,
                    "撤回授权图层后仍有像素变化", code="OUTSIDE_MASK", variant=branch, shot=shot)
            checked[branch] = proof
            counts["masked_frame_comparisons"] += len(rolled_back)
    timing["segment_qa"] += perf_counter()-start
    asset = repo.put(file, "clip", "campaign/"+key)
    return dict(asset=asset.model_dump(), yuv=hashes, rendered=digest(raw), prior_rgb_proof=checked,
                audit=audit, shot=shot, shape=variant[-1])


def check_film(media, file, doc, variant, expected):
    probe = media.probe(file, spec(variant), doc.total, starts=doc.starts)
    actual = media.frame_hashes(file, doc.total)
    require(actual == expected, "解码结果与获准片段不一致", code="FILM_MISMATCH", variant=variant,
            differences=[i for i, (a, b) in enumerate(zip(actual, expected)) if a != b][:12])
    return actual, {k: v for k, v in probe.items() if k != "pts"}


def check_movies(media, folder, doc, expected, *, workers=None):
    """Bound concurrent FFmpeg processes. Only the caller publishes or mutates project state."""
    def check(variant):
        video = folder/"videos"/(variant+".mp4")
        return check_film(media, video, doc, variant, expected[variant])

    limit = workers or max(1, min(3, (os.cpu_count() or 1)//4))
    with ThreadPoolExecutor(max_workers=limit, thread_name_prefix="campaign-decode") as pool:
        return dict(zip(VARIANTS, pool.map(check, VARIANTS)))


def verify_crop(media, file, variant, record, image):
    src = still(media, file, variant, record["frame"])
    with Image.open(image) as cover:
        require(cover.format == "PNG" and cover.mode == "RGB" and cover.size == (720, 960)
                and cover.tobytes() == src.crop(record["crop"]).tobytes(),
                "封面不是来自声明帧的无损裁切", code="COVER_MISMATCH", variant=variant)


def _cover(media, stage, build, variant, previous, revision, hashes, counts):
    rec = build.geometry["covers"][variant]
    dest = stage/"covers"/(variant+".png")
    file = stage/"videos"/(variant+".mp4")
    price = build.settings.price_id if rec["shot"] == "offer" else None
    source = hashes[rec["frame"]]
    if variant in build.plan["covers"]:
        frame, = read_frames(media, file, spec(variant), rec["frame"], 1)
        frame.crop(rec["crop"]).save(dest, compress_level=3)
        counts["cover_calls"] += 1
        origin = revision
    else:
        old = previous.project["covers"][variant]
        require(source == old["frame_hash"] and old["crop"] == rec["crop"] and old["price_id"] == price,
                "未授权的封面变更", code="COVER_MISMATCH", variant=variant)
        origin = old["origin_revision"]
        shutil.copyfile(previous.cover(variant), dest)
    if variant in build.plan["covers"]:
        verify_crop(media, file, variant, rec, dest)
    else:
        require(sha(dest) == old["sha256"], "复用封面摘要不符", code="COVER_MISMATCH", variant=variant)
    return dict(**rec, frame_hash=source, price_id=price, sha256=sha(dest), source_revision=revision,
                origin_revision=origin, review="geometry_and_decoded_source", human_review="pending")


def execute(repo, media, stage, revision, build, previous):
    plan, doc = build.plan, build.doc
    counts = dict(encode_calls=0, encoded_frames=0, mux_calls=0, cover_calls=0,
                  reused_references=0, shared_references=0, copied_movies=0,
                  provider_calls=0, external_cost_usd=0, masked_frame_comparisons=0)
    timing = dict(render_encode=0., segment_qa=0., mux=0., full_film_qa=0., covers=0.)
    segments, frames, covers, films = {}, {}, {}, {}
    for key, consumers in plan["consumers"].items():
        if key in plan["render"]:
            segments[key] = _encode(repo, media, stage, build, key, plan["render"][key], counts, timing,
                                    previous)
            counts["shared_references"] += len(consumers)-1
        else:
            segments[key] = build.bank[key]
            counts["reused_references"] += len(consumers)
    counts["protected_frames"] = 0
    (stage/"videos").mkdir()
    (stage/"covers").mkdir()
    expected = {}
    for variant in VARIANTS:
        joined = stage/"videos"/(variant+".mp4")
        records = [segments[plan["refs"][variant][shot]] for shot in SHOTS]
        start = perf_counter()
        if variant in plan["remux"]:
            media.join([segment(repo.root, r) for r in records], joined, spec(variant))
            counts["mux_calls"] += 1
        else:
            shutil.copyfile(previous.video(variant), joined)
            counts["copied_movies"] += 1
        timing["mux"] += perf_counter()-start
        expected[variant] = [frame for r in records for frame in r["yuv"]]
    start = perf_counter()
    decoded = check_movies(media, stage, doc, expected)
    timing["full_film_qa"] = perf_counter()-start
    for variant, (hashes, probe) in decoded.items():
        joined = stage/"videos"/(variant+".mp4")
        for a, b in plan["protected"][variant]:
            require(hashes[a:b] == previous.frames[variant][a:b], "授权范围外画面已变化",
                    code="OUT_OF_SCOPE", variant=variant, interval=[a, b])
            counts["protected_frames"] += b-a
        frames[variant] = hashes
        start = perf_counter()
        covers[variant] = _cover(media, stage, build, variant, previous, revision, hashes, counts)
        timing["covers"] += perf_counter()-start
        films[variant] = dict(**probe, sha256=sha(joined), layers_checked_via="segment_yuv_equality")
    require(counts["encode_calls"] == len(plan["render"])
            and counts["encoded_frames"] == plan["budget"]["encoded_frames"]
            and counts["mux_calls"] == len(plan["remux"]) and counts["cover_calls"] == len(plan["covers"]),
            "实际执行与授权计划不一致", code="RUN_SCOPE")
    verification = dict(schema_version=1, revision=revision, status="verified",
                        hero_frames_checked=build.geometry["unique_frames_checked"],
                        videos=films, covers=covers, counts=counts, seconds=timing,
                        protected_frame_differences=0, optional_ocr="not_run", human_review="pending",
                        diagnosed=build.case["findings"] if build.case else [])
    return segments, frames, verification
