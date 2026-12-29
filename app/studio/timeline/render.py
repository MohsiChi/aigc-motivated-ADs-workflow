"""Reusable per-segment renderer. Candidate previews use the same frame generator."""
from __future__ import annotations

import hashlib
import math
import shutil
from contextlib import ExitStack, closing
from dataclasses import dataclass
from time import monotonic

from PIL import Image, ImageDraw

from ..media import OPTIONS, _pipe
from ..models import Clip, require
from .artwork import load_layer, place
from .schema import Layer, SequenceRevision
from .timing import Pose, center, node_key, pose, segments

LIGHT_RGB = (255, 242, 163)


def read_frames(tools, path, spec, start, length):
    """Seek to a half-frame before the first sample, including millisecond-quantized RGB plates."""
    seek = [tools.ffmpeg, *OPTIONS, "-threads", "3"]
    if start:
        seek += ["-ss", f"{(start-.5)*spec.fps[1]/spec.fps[0]:.9f}"]
    args = [*seek, "-i", str(path), "-map", "0:v:0", "-frames:v", str(length),
            "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    size = spec.width*spec.height*3
    with _pipe(args) as stream:
        for i in range(length):
            data = stream.read(size)
            require(len(data) == size, "底片或成片缺帧", file=path.name, frame=i+start, code="FRAME_COUNT")
            yield Image.frombytes("RGB", spec.size, data)


def _ribbon(outgoing, incoming, t, i):
    """An opaque two-step wipe for plates with baked type. Never mix the two source frames."""
    w, h = outgoing.size
    incoming_side = i >= t.overlap//2
    background = (incoming if incoming_side else outgoing).copy()
    pen = ImageDraw.Draw(background)
    forward = t.incoming.center[0] >= t.outgoing.center[0]
    lead = i if not incoming_side else t.overlap-1-i
    half = (t.overlap-1)//2
    u = min(1., lead/max(1, half))
    distance = (w*1.44)*(.5-.5*math.cos(u*math.pi))-w*.16
    edge = 0 if forward != incoming_side else w
    side = 1 if edge == 0 else -1
    for k, tone in enumerate(["#fb7250", "#ffb042", "#ffedaa"]):
        base = distance-k*.074*w
        line = [(round(edge+side*(base+.12*w*math.sin(y/h*math.pi*1.6+2.1))), y)
                for y in range(0, h+9, 8)]
        pen.polygon([(edge, 0), *line, (edge, h)], fill=tone)
    return background


def wipe(outgoing, incoming, t, i):
    if i == 0:
        return outgoing
    if i == t.overlap-1:
        return incoming
    if t.kind == "ribbon_relay":
        return _ribbon(outgoing, incoming, t, i)
    u = i/(t.overlap-1)
    w = outgoing.width
    extent = max(24, round(w*.26))
    mid = round((w+extent)*u*u*(3-2*u))
    row = bytes(max(0, min(255, (mid-x)*255//extent)) for x in range(w))
    if t.incoming.center[0] < t.outgoing.center[0]:
        row = row[::-1]
    matte = Image.frombytes("L", (w, 1), row).resize(outgoing.size, Image.Resampling.NEAREST)
    return Image.composite(incoming, outgoing, matte)


def paint_light(image, relay, offset):
    """The highlight is part of the handoff. Annotations live exclusively in review PNGs."""
    x, y = center(relay, offset)
    x, y = round(x), round(y)
    draw = ImageDraw.Draw(image, "RGBA")
    for radius, alpha in ((23, 20), (18, 27), (13, 36)):
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=(*LIGHT_RGB, alpha))
    if offset:
        for i in range(max(0, offset-4), offset):
            a = center(relay, i)
            b = center(relay, i+1)
            draw.line([a, b], fill=(*LIGHT_RGB, max(10, 150-(offset-i)*30)), width=3)
    draw.ellipse((x-9, y-9, x+9, y+9), fill=(12, 43, 62), outline=LIGHT_RGB, width=1)
    draw.ellipse((x-5, y-5, x+5, y+5), fill=LIGHT_RGB)


@dataclass
class Placement:
    layer: Layer
    image: Image.Image
    xy: tuple[int, int]
    pose: Pose | None

    @property
    def box(self):
        x, y = self.xy
        return [x, y, x+self.image.width, y+self.image.height]


@dataclass
class Frame:
    index: int
    plate: Image.Image
    scene_id: str
    local: int
    placements: list[Placement]


def positioned(repo, s, local, effects, images):
    placements = []
    for l in s.layers:
        if not l.start <= local < (l.end or s.length):
            continue
        if l.image.sha256 not in images:
            images[l.image.sha256] = load_layer(repo, l)
        image = images[l.image.sha256]
        transform = None
        xy = (l.x, l.y)
        if l.motion or l.effect or l.rig:
            transform = pose(l, local, s.length, effects.get(l.effect))
            xy = tuple(transform.bounds(image.size)[:2])
            image = place(image, transform)
        placements.append(Placement(l, image, xy, transform))
    return placements


def layout_frames(repo, tools, seq, part, *, start=0, stop=None, overrides=None):
    stop = part.length if stop is None else stop
    images = dict(overrides or {})
    effects = {e.id: e for e in seq.effects}
    with ExitStack() as stack:
        streams = [stack.enter_context(closing(read_frames(
            tools, repo.path(s.plate.path), seq.spec, first+start, stop-start))) for s, first in part.inputs]
        for i in range(start, stop):
            plates = [next(source) for source in streams]
            bg = wipe(*plates, part.relay, i) if part.relay else plates[0]
            if part.relay:
                paint_light(bg, part.relay, i)
            s, local = part.foreground(i)
            placements = positioned(repo, s, local, effects, images)
            yield Frame(part.start+i, bg, s.id, local, placements)
        for stream in streams:
            require(next(stream, None) is None, "输入超出片段范围")


def paint(frame):
    result = frame.plate
    for item in frame.placements:
        result.paste(item.image, item.xy, item.image.getchannel("A"))
    return result


def render_range(repo, tools, seq, start, end, *, overrides=None):
    for part in segments(seq):
        a, b = max(part.start, start), min(part.end, end)
        if b <= a:
            continue
        with closing(layout_frames(repo, tools, seq, part, start=a-part.start, stop=b-part.start,
                                   overrides=overrides)) as stream:
            for frame in stream:
                yield paint(frame)


def compose(repo, tools, stage, seq, nodes, *, parent=None, plan=None, target=None):
    revision = f"r{int(parent.record.revision[1:])+1:04d}" if parent else "r0001"
    source = target or parent
    clips = {}
    for part in segments(seq):
        started = monotonic()
        if source and part.key in plan["compute_scope"]["reuse"]:
            clip = source.record.clips[part.key]
            details = dict(action="reused", source=source.record.revision)
        else:
            tmp = stage.parent/"scene.mp4"
            with closing(render_range(repo, tools, seq, part.start, part.end)) as stream:
                hashes = tools.encode(tmp, stream, seq.spec)
            require(len(hashes) == part.length, "片段编码输入不足", code="FRAME_COUNT", node=part.key)
            clip = Clip(file=repo.put(tmp, "clip", part.key), input_rgb_sha256=hashes,
                        node_key=node_key(seq, part, tools.versions))
            details = dict(action="encoded")
        clips[part.key] = clip
        nodes.append(dict(node=part.key, key=clip.node_key, frames=part.length, output=clip.file.path,
                          seconds=round(monotonic()-started, 4), **details))
    start = monotonic()
    if target:
        shutil.copyfile(target.directory/"final.mp4", stage/"final.mp4")
        nodes.append(dict(node="restore_copy", action="copied", source=target.record.revision,
                          seconds=round(monotonic()-start, 4)))
    else:
        tools.join([repo.path(c.file.path) for c in clips.values()], stage/"final.mp4", seq.spec)
        nodes.append(dict(node="mux", action="stream_copy", inputs=[c.file.sha256 for c in clips.values()],
                          seconds=round(monotonic()-start, 4)))
    return SequenceRevision(schema_version=1, revision=revision, parent=parent.record.revision if parent else None,
                            creative=seq, clips=clips)


def counters(nodes):
    def frames(kind):
        return sum(n["frames"] for n in nodes if n["action"] == kind)

    return dict(encoded_frames=frames("encoded"), reused_frames=frames("reused"),
                encode_calls=sum(n["action"] == "encoded" for n in nodes),
                reused_clips=sum(n["action"] == "reused" for n in nodes),
                plate_frames=sum(n["frames"] for n in nodes if n["node"].startswith("plate:")),
                mux_calls=sum(n["node"] == "mux" for n in nodes), provider_calls=0, external_cost_usd=0)


def rgb_hash(image):
    return hashlib.sha256(image.tobytes()).hexdigest()
