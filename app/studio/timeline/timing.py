"""Integer timeline shared by planning, rendering, preview and verification."""
from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from ..models import StudioError, digest
from .schema import Manifest, Motion, Relay, Sequence, Shot

COMPOSITOR = "plate-relay-overlay/2"
SAMPLE_RULE = "cumulative-seconds-half-up/1"
RIG_RULE = "similarity-landmarks/1"
RELAY_RULE = "hermite-relay/1"
EFFECT = "sway/1"


def durations(seconds, fps):
    """Round boundaries once, then difference. 2.02 + 2.02 at 25 fps gives 51 + 50."""
    total, start = Decimal(0), 0
    lengths = []
    for v in seconds:
        total += Decimal(str(v))
        end = int((total*fps[0]/fps[1]).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        if end <= start:
            raise StudioError("BAD_DURATION", "分镜时长不足一帧", exit_code=2)
        lengths.append(end-start)
        start = end
    return lengths


@dataclass(frozen=True)
class Segment:
    key: str
    start: int
    end: int
    # Each input starts at the given local frame. A bridge consumes both at once.
    inputs: tuple[tuple[Shot, int], ...]
    relay: Relay | None = None

    @property
    def length(self):
        return self.end-self.start

    def visible(self, scene):
        # Cross the backgrounds, cut the foreground exactly once. Never dissolve two subtitles.
        if not self.relay:
            return 0, self.length
        mid = self.length//2
        return (0, mid) if scene.id == self.relay.left else (mid, self.length)

    def active_layers(self, scene, first):
        a, b = self.visible(scene)
        return [l for l in scene.layers if l.start < first+b and (l.end or scene.length) > first+a]

    def foreground(self, offset):
        scene, first = self.inputs[int(self.relay is not None and offset >= self.length//2)]
        return scene, first+offset

    def describe(self):
        return dict(node=self.key, frames=[self.start, self.end],
                    inputs=[dict(scene_id=s.id, local_frames=[a, a+self.length],
                                 foreground=[self.start+k for k in self.visible(s)],
                                 layers=[l.id for l in self.active_layers(s, a)]) for s, a in self.inputs],
                    transition=self.relay.model_dump() if self.relay else None)


def segments(seq: Manifest | Sequence):
    result = []
    after = {t.left: t for t in seq.transitions}
    scenes = {s.id: s for s in seq.scenes}
    prior = 0
    for s, a, b in seq.timeline():
        t = after.get(s.id)
        last = s.length-(t.overlap if t else 0)
        if last > prior:
            result.append(Segment("body:"+s.id, a+prior, a+last, ((s, prior),)))
        if t:
            result.append(Segment("relay:"+t.id, b-t.overlap, b, ((s, last), (scenes[t.right], 0)), t))
        prior = t.overlap if t else 0
    return result


def node_key(seq, part, versions):
    inputs = []
    effects = {e.id: e for e in seq.effects}
    for s, first in part.inputs:
        layers = []
        for l in part.active_layers(s, first):
            layers.append(dict(layer=l.model_dump(), effect=effects[l.effect].model_dump() if l.effect else None))
        inputs.append(dict(plate=s.plate.sha256, length=s.length, first=first, overlays=layers))
    return digest(dict(spec=seq.spec.model_dump(), length=part.length, inputs=inputs,
                       relay=part.relay.model_dump() if part.relay else None, compositor=COMPOSITOR,
                       effects=EFFECT, relay_version=RELAY_RULE, tools=versions))


def center(t: Relay, frame: int):
    """Cubic Hermite interpolation. Endpoint velocities are in pixels per display frame."""
    n = t.overlap-1
    u = frame/n
    a, b = t.outgoing, t.incoming
    return tuple((2*u**3-3*u**2+1)*x + (u**3-2*u**2+u)*n*vx
                 + (-2*u**3+3*u**2)*y + (u**3-u**2)*n*vy
                 for x, y, vx, vy in zip(a.center, b.center, a.velocity, b.velocity))


@dataclass(frozen=True)
class Pose:
    x: float
    y: float
    angle: float
    scale: float

    def map(self, point, size):
        # Geometry uses pixel centers. Pillow affine coefficients use pixel corners.
        u = (point[0]-(size[0]-1)/2)*self.scale
        v = (point[1]-(size[1]-1)/2)*self.scale
        c, s = math.cos(self.angle), math.sin(self.angle)
        return (self.x+c*u-s*v, self.y+s*u+c*v)

    def bounds(self, size):
        dx, dy = [v*self.scale/2 for v in size]
        c, s = abs(math.cos(self.angle)), abs(math.sin(self.angle))
        w, h = c*dx+s*dy, s*dx+c*dy
        return [math.floor(self.x+.5-w), math.floor(self.y+.5-h),
                math.ceil(self.x+.5+w), math.ceil(self.y+.5+h)]


def pose(layer, i, length, effect=None):
    u = (i-layer.start) / max(1, (layer.end or length)-layer.start-1)
    m = layer.motion or Motion()
    sway = effect.amplitude_px*math.sin(2*math.pi*effect.cycles*u) if effect else 0.
    return Pose(layer.x+(layer.width-1)/2+u*m.offset[0]+sway,
                layer.y+(layer.height-1)/2+u*m.offset[1],
                math.radians(m.angle[0]+(m.angle[1]-m.angle[0])*u),
                m.scale[0]+(m.scale[1]-m.scale[0])*u)


def preflight(seq):
    """Check all animated extents and card clearances, including the two bridge handles."""
    effects = {e.id: e for e in seq.effects}
    for part in segments(seq):
        if part.relay:
            for i in range(part.length):
                x, y = center(part.relay, i)
                if not (10 <= x < seq.spec.width-10 and 10 <= y < seq.spec.height-10):
                    raise StudioError("RELAY_CLIPPED", "接镜锚点超出画面", node=part.key, frame=i+part.start)
        for s, first in part.inputs:
            a, b = part.visible(s)
            for l in part.active_layers(s, first):
                for i in range(max(first+a, l.start), min(first+b, l.end or s.length)):
                    box = (pose(l, i, s.length, effects.get(l.effect)).bounds((l.width, l.height))
                           if l.motion or l.effect else l.bounds())
                    x, y, r, d = box
                    left, top, right, bottom = s.safe
                    if not (left <= x < r <= right and top <= y < d <= bottom):
                        raise StudioError("OUT_OF_BOUNDS", "图层超出安全画布", scene_id=s.id, layer_id=l.id,
                                          frame=i+part.start-first, box=box, safe=s.safe)
                    for region in s.protected:
                        if not region.start <= i < (region.end or s.length):
                            continue
                        x0, y0, x1, y1 = region.box
                        if max(x0-r, y0-d, x-x1, y-y1) < region.clearance_px:
                            raise StudioError("PROTECTED_OVERLAP", "图层侵入保护区", scene_id=s.id,
                                              layer_id=l.id, target=region.id, frame=i+part.start-first)
    for s in seq.scenes:
        visible = {l.id for p in segments(seq) for shot, first in p.inputs if shot.id == s.id
                   for l in p.active_layers(shot, first)}
        if missing := {l.id for l in s.layers}-visible:
            raise StudioError("HIDDEN_LAYER", "图层全部落在接镜的隐藏半段", scene_id=s.id, layers=sorted(missing))
