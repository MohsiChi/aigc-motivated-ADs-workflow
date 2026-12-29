"""Short proxies and contact sheets never count toward final acceptance."""
from __future__ import annotations

import uuid
from contextlib import closing

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..media import OPTIONS, _pipe
from ..models import StudioError, require
from ..project import sha, write_json
from .catalog import binding
from .planning import bind_overlay, propose
from .render import read_frames, render_range
from .timing import segments


def _proxy(tools, frames, file, spec, count):
    factor = min(1, 640/max(spec.size))
    size = tuple(max(2, 2*round(k*factor/2)) for k in spec.size)
    proxy = spec.model_copy(update=dict(width=size[0], height=size[1], transition="cut"))
    with closing(frames):
        stats = tools.encode(file, (im.resize(size, Image.Resampling.LANCZOS) for im in frames), proxy)
    require(len(stats) == count, "预览长度不符", code="FRAME_COUNT")
    probe = tools.probe(file, proxy, count)
    return dict(size=list(size), frames=probe["frames"], sha256=sha(file), fps=probe["fps"])


def _destination(repo):
    folder = f"previews/{uuid.uuid4().hex}"
    root = repo.path(folder)
    root.mkdir(parents=True)
    return root, folder


def range_preview(repo, tools, snap, start, end, request, plan_id, target=None):
    seq = snap.record.creative
    if (type(start) is not int or type(end) is not int or not 0 <= start < end <= seq.total):
        raise StudioError("INVALID_RANGE", "请指定合法的左闭右开区间", exit_code=2, total=seq.total)
    if (request is None) != (plan_id is None):
        raise StudioError("INVALID_REQUEST", "候选预览须同时指定请求和计划摘要", exit_code=2)
    overrides = {}
    if request is not None:
        plan, seq = propose(snap, request, tools.versions, target, binding(repo, seq, request))
        if plan["plan_id"] != plan_id:
            raise StudioError("STALE_PLAN", "预览计划已变化")
        overrides = bind_overlay(seq, plan, repo)
    root, folder = _destination(repo)
    stream = render_range(repo, tools, seq, start, end, overrides=overrides)
    media = _proxy(tools, stream, root/"preview.mp4", seq.spec, end-start)
    data = dict(schema_version=1, revision=snap.record.revision, proxy=True, plan_id=plan_id, media=media,
                frames=[start, end], video=f"{folder}/preview.mp4", status="preview")
    write_json(root/"preview.json", data)
    return data


def loops(tools, folder, seq):
    margin = round(seq.spec.fps[0]/seq.spec.fps[1]/2)
    result = []
    for p in segments(seq):
        if not p.relay:
            continue
        start, end = max(0, p.start-margin), min(seq.total, p.end+margin)
        rel = f"review/loop-{len(result)+1}.mp4"
        stream = read_frames(tools, folder/"final.mp4", seq.spec, start, end-start)
        media = _proxy(tools, stream, folder/rel, seq.spec, end-start)
        result.append(dict(id=p.relay.id, frames=[start, end], proxy=True, video=rel, media=media))
    return result


def still(tools, path, spec, i):
    with closing(read_frames(tools, path, spec, i, 1)) as it:
        image = next(it)
        require(next(it, None) is None, "审片图帧数错误")
    return image


def picks_from_video(tools, path, spec, indexes):
    """Extract sorted frame numbers in one decoder pass, even on variable GOP lengths."""
    numbers = sorted(set(indexes))
    require(all(type(i) is int and i >= 0 for i in numbers), "抽帧范围无效")
    if not numbers:
        return
    clause = "+".join(f"eq(n,{i})" for i in numbers)
    args = [tools.ffmpeg, *OPTIONS, "-threads", "4", "-i", str(path), "-map", "0:v:0",
            "-vf", f"select='{clause}'", "-fps_mode", "passthrough", "-pix_fmt", "rgb24",
            "-f", "rawvideo", "pipe:1"]
    size = spec.width*spec.height*3
    with _pipe(args) as stream:
        for i in numbers:
            data = stream.read(size)
            require(len(data) == size, "审片抽帧不足", frame=i, code="FRAME_COUNT")
            yield i, Image.frombytes("RGB", spec.size, data)
        require(not stream.read(1), "审片抽帧多于请求")


def contact(tools, seq, path, out):
    picks = []
    parts = segments(seq)
    for s, _, _ in seq.timeline():
        visible = [(p.start+a, p.start+b) for p in parts for shot, _ in p.inputs
                   if shot.id == s.id for a, b in [p.visible(s)]]
        # Prefer clean scene frames over half-covered handles. The latter have their own loops.
        body = next((p for p in parts if p.key == "body:"+s.id), None)
        first, last = (body.start, body.end-1) if body else (visible[0][0], visible[-1][1]-1)
        picks.append(dict(scene_id=s.id, frames=[first, (first+last)//2, last]))
    w, h = (224, 316) if seq.spec.height > seq.spec.width else (336, 195)
    canvas = Image.new("RGB", (3*(w+10)+10, (h+38)*len(picks)+10), "#0c1a23")
    pen = ImageDraw.Draw(canvas)
    font = ImageFont.load_default(size=15)
    coords = {}
    for j, item in enumerate(picks):
        for k, i in enumerate(item["frames"]):
            x, y = 10+k*(w+10), 10+j*(h+38)
            coords.setdefault(i, []).append((x, y))
            pen.text((x+3, y+h+5), f"{item['scene_id'][:18]}   /   {i:04d}", font=font, fill="#cae9d9")
    for i, frame in picks_from_video(tools, path, seq.spec, coords):
        thumb = ImageOps.pad(frame, (w,h), color="#152634")
        for xy in coords[i]:
            canvas.paste(thumb, xy)
    canvas.save(out)
    return picks


def storyboard(repo, tools, snap):
    root, folder = _destination(repo)
    picks = contact(tools, snap.record.creative, snap.directory/"final.mp4", root/"storyboard.png")
    data = dict(schema_version=1, status="preview", proxy=True, revision=snap.record.revision,
                image=folder+"/storyboard.png", samples=picks)
    write_json(root/"preview.json", data)
    return data
