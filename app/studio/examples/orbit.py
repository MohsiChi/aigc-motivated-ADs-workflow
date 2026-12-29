"""Original motion graphic, two instances of one motion effect and a locked coda."""
from __future__ import annotations

import argparse
import math
import random
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw

from ..media import Media
from ..models import Spec
from ..project import write_json
from .cup import _gradient, _type
from .landmarks import glyph, registration

SIZE = (960, 540)
TIMING = [("launch", 75), ("drift", 75), ("bloom", 65)]
ACCENTS = ["#75f5c9", "#ff9d86", "#f8cf78"]
TITLES = [("Orbital", "forms"), ("Phase", "shift"), ("In", "motion")]


@lru_cache(maxsize=3)
def ground(j):
    top, dark, bright = [("#102638", "#071829", "#265478"), ("#17162e", "#0e142d", "#593563"),
                         ("#092230", "#091628", "#355569")][j]
    base = _gradient(SIZE, [(0, top), (.68, dark), (1, "#071420")])
    halo = Image.radial_gradient("L").resize((860, 820)).point(lambda n: round(145*(1-n/255)**2))
    base.paste(bright, (222, -142, 1082, 678), halo)
    rng = random.Random(j+998)
    d = ImageDraw.Draw(base, "RGBA")
    for _ in range(700):
        x, y = rng.randrange(960), rng.randrange(540)
        d.point((x, y), (219, 246, 236, rng.randrange(10, 130)))
    for x in range(44, 932, 43):
        for y in range(84, 475, 43):
            d.point((x, y), (213, 247, 245, 62))
    for y in (66, 475):
        d.line((48, y, 912, y), (210, 236, 228, 70))
    for x in (48, 912):
        d.line((x, 62, x, 70), (210, 236, 228, 150))
    for x in (54, 65, 76):
        d.polygon([(x, 29), (x+5, 29), (x-1, 43), (x-6, 43)], fill=ACCENTS[j])
    _type(base, "FORM STUDIES", (99, 36), 15, "#e6eee4", spacing=3, align="left")
    _type(base, f"0{j+1}   /   03", (912, 36), 16, ACCENTS[j], spacing=2, align="right")
    _type(base, "KINETIC ARCHIVE     /     SERIES  04", (51, 506), 12, "#9bbbc8", spacing=2, align="left")
    _type(base, ["VECTOR  A", "VECTOR  B", "ORBIT  C"][j], (910, 506), 13, ACCENTS[j], spacing=2, align="right")
    for k, word in enumerate(TITLES[j]):
        _type(base, word, (49, 203+k*87), 92, "#f4f0df" if k==0 else ACCENTS[j], stroke=1.75, align="left")
    _type(base, ["I    /    AXIS", "II    /    DRIFT", "III    /    FIELD"][j], (53, 125), 15, ACCENTS[j],
          spacing=2, align="left")
    return base


def background(j, i, n):
    u = i/(n-1)
    phase = u*math.tau
    im = ground(j).copy()
    lines = Image.new("RGBA", (1240, 816))
    draw = ImageDraw.Draw(lines)
    primary = [(84, 218, 189), (247, 125, 110), (254, 191, 79)][j]
    for k in range(26):
        a = k/25
        angle = (a-.5)*(1.6 if j==2 else 1.15)+.22*math.sin(phase*.7+j)+j*.42+u*.5
        c, s = math.cos(angle), math.sin(angle)
        ru = 199+50*math.sin(a*3.1+u*1.5)
        rv = 78+76*math.cos(a*3+phase*.34)**2
        if j==2:
            ru = 180+29*math.sin(a*6+phase)
            rv = 58+68*math.sin(a*5+phase)
            c, s = math.cos(a*math.pi+u), math.sin(a*math.pi+u)

        def orbit(t):
            phi = t*math.tau+phase*(.4+a*.15)
            radius = 1+.065*math.sin(phi*(3+j)+phase+a*3.2)
            x, y = ru*math.cos(phi)*radius, rv*math.sin(phi)*radius
            return round(620+2*(c*x-s*y)), round(408+2*(s*x+c*y))

        draw.line([orbit(q/160) for q in range(161)], fill=(*primary, 85+int(a*145)), width=2)
        if k%4==0:
            x, y = orbit(.2+.42*a+.25*u)
            r = 4+k%7
            draw.ellipse((x-r, y-r, x+r, y+r), fill=(*primary, 255))
    if j==2:
        for k in range(8, 0, -1):
            r = k*8+round(7*math.sin(phase))
            draw.ellipse((620-r, 408-r, 620+r, 408+r), fill=(248, 127+15*(8-k), 68+14*(8-k), 255))
        draw.ellipse((590, 378, 650, 438), fill="#fff9db")
    lines = lines.resize((620, 408), Image.Resampling.LANCZOS)
    im.paste(lines, (350, 67), lines)
    d = ImageDraw.Draw(im, "RGBA")
    for k in range(36):
        x = 49+7*k
        height = (2+9*(.5+.5*math.cos(k/2-phase))**2)
        d.line((x, 406-height, x, 406+height), fill=ACCENTS[j] if k<round(u*36) else "#415265", width=2)
    return im


def manifest():
    assets, scenes = [], []
    for j, (key, n) in enumerate(TIMING):
        assets.append(dict(id="field"+str(j), path=key+".mp4", use="render"))
        layers = []
        if j < 2:
            assets.append(dict(id="module"+str(j), path=f"glyph-{j}.png", use="render"))
            layers.append(dict(kind="image", id="rotor", asset="module"+str(j), x=494 if not j else 511,
                               y=139, motion=dict(offset=[36., 9.] if not j else [-26., 4.],
                                                  angle=[-17., 12.] if not j else [12., -14.],
                                                  scale=[.85, 1.04] if not j else [1.04, .82]),
                               effect="pendulum", rig=registration("fitted" if j else "target")))
        scenes.append(dict(id=key, source="field"+str(j), length=n, locked=j==2, layers=layers))
    assets.append(dict(id="guide", path="color-guide.png", use="reference_only"))
    handoff = dict(id="transfer", left="launch", right="drift", overlap=15, editable=True,
                   outgoing=dict(center=[290., 370.], velocity=[9., -3.]),
                   incoming=dict(center=[435., 321.], velocity=[10., -4.]), speed_limit=14.)
    return dict(schema_version=1, title="Orbital Forms · 形流", assets=assets, scenes=scenes,
                spec=dict(width=960, height=540, fps=[25, 1], transition="relay"),
                effects=[dict(id="pendulum", amplitude_px=64, cycles=1.25, editable=True)],
                expected_frames=200, transitions=[handoff], budget=dict(max_encode_frames=135))


def build(folder):
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=False)
    tools = Media.discover()
    spec = Spec(width=SIZE[0], height=SIZE[1], fps=[25, 1])
    for j, (key, n) in enumerate(TIMING):
        tools.encode(root/(key+".mp4"), (background(j, i, n) for i in range(n)), spec)
        if j < 2:
            glyph(j).save(root/f"glyph-{j}.png")
    glyph(2).save(root/"color-guide.png")
    write_json(root/"manifest.json", manifest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    build(parser.parse_args().out)
