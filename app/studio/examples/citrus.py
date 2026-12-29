"""Create a real offline V1 storyboard + MP4 task snapshot, then hand it to Studio."""
from __future__ import annotations

import argparse
import math
import os
import random
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from ..media import Media
from ..models import Spec
from ..project import write_json
from .cup import _gradient, _type

SIZE = (720, 1280)
INK, TEAL = "#073f42", "#0f7471"
CREAM, PEEL, CORAL = "#fff6cd", "#ffad32", "#ff5446"
STORY = [
    (7, 75, "阳光入罐", "把阳光装进一罐气泡里"),
    (19, 124, "果香绽放", "西柚果香，轻盈气泡"),
    (4, 75, "海边小憩", "冰镇一下，慢慢享受"),
]


def _rosette(draw, x, y, radius, color, hole=None):
    for k in range(9):
        a = math.tau*k/9
        dx, dy = math.cos(a), math.sin(a)
        draw.line((x+.38*radius*dx, y+.38*radius*dy, x+radius*dx, y+radius*dy),
                  fill=color, width=max(2, round(radius*.21)))
    if hole:
        r = round(radius*.18)
        draw.ellipse((x-r, y-r, x+r, y+r), fill=hole)


@lru_cache(maxsize=4)
def fruit(diameter):
    n = 440
    fruit = Image.new("RGBA", (n, n))
    pen = ImageDraw.Draw(fruit)
    rng = random.Random(475)
    for inset, color in [(0, "#fa8325"), (8, "#ffbe47"), (21, "#ffeaae"), (32, "#fff3bd")]:
        pen.ellipse((inset, inset, n-1-inset, n-1-inset), fill=color)
    for k in range(11):
        a, b = k*360/11+1.3, (k+1)*360/11-1.3
        pen.pieslice((36, 36, 404, 404), a, b, fill=["#ff704b", "#fa6046", "#ff8753"][k%3])
        for _ in range(62):
            phi = math.radians(rng.uniform(a+1, b-1))
            r = rng.uniform(32, 171)
            delta = rng.uniform(5, 13)
            x, y = 220+r*math.cos(phi), 220+r*math.sin(phi)
            pen.line((x, y, x+delta*math.cos(phi), y+delta*math.sin(phi)),
                     fill=rng.choice(["#ff996a", "#f95740", "#ffad70"]), width=rng.choice([2, 3, 4]))
    pen.ellipse((202, 202, 238, 238), fill="#fff3bd")
    return fruit.resize((diameter, diameter), Image.Resampling.LANCZOS)


@lru_cache(maxsize=1)
def can():
    w, h = 512, 1120
    im = Image.new("RGBA", (w, h))
    pen = ImageDraw.Draw(im)
    silver = [(0, "#4e6b68"), (.05, "#9cae9e"), (.14, "#faf9e4"), (.27, "#8c9b94"),
              (.32, "#eff0d8"), (.52, "#ffffff"), (.63, "#b6bfb6"), (.83, "#828b82"),
              (.91, "#f9fadd"), (1, "#4a5e59")]
    metal = _gradient((452, 1087), silver, True)
    mask = Image.new("L", metal.size)
    ImageDraw.Draw(mask).rounded_rectangle((3, 1, 448, 1086), radius=28, fill=255)
    im.paste(metal, (30, 21), mask)
    shape = Image.new("L", (w, h))
    d = ImageDraw.Draw(shape)
    d.polygon([(48, 38), (464, 38), (468, 60), (496, 105), (501, 129),
               (501, 1018), (488, 1048), (465, 1075), (47, 1075), (22, 1044), (11, 1018),
               (11, 126), (19, 98), (46, 59)], fill=255)
    foil = Image.new("RGB", (w, h), "#ffe497")
    deco = ImageDraw.Draw(foil)
    deco.ellipse((-155, 435, 663, 1260), fill="#ff6848")
    deco.ellipse((-54, 547, 660, 1210), fill="#f5483c")
    _rosette(deco, 256, 193, 56, INK, INK)
    _type(foil, "SOLI", (256, 354), 168, INK, spacing=-3, stroke=6)
    _type(foil, "S P A R K L I N G", (256, 476), 34, INK, spacing=1, stroke=1)
    citrus = fruit(314)
    foil.paste(citrus, (99, 536), citrus)
    _type(foil, "PINK POMELO", (256, 919), 48, CREAM, spacing=.5, stroke=1.3)
    _type(foil, "330 mL   /   CITRUS", (256, 990), 25, CREAM, spacing=2, stroke=.4)
    shade = _gradient((w, h), [(0, "#806552"), (.12, "#c0ae98"), (.23, "#f4edd9"),
                                   (.39, "#ffffff"), (.61, "#fffaf5"), (.84, "#d7c8ac"),
                                   (.95, "#b19a80"), (1, "#775e56")], True)
    foil = ImageChops.multiply(foil, shade)
    gloss = _gradient((w, h), [(0, "#11110d"), (.05, "#444525"), (.09, "#10180d"),
                                   (.2, "#141407"), (.29, "#49452a"), (.34, "#0c0d08"),
                                   (.56, "#000000"), (.82, "#131005"), (.91, "#3b3a2c"),
                                   (.94, "#121509"), (1, "#040601")], True)
    foil = ImageChops.screen(foil, gloss)
    im.paste(foil, mask=shape)
    for y, color in [(47, "#69523a"), (52, "#ffeac0"), (1072, "#bd4e37"), (1077, "#7b786d")]:
        pen.line((46, y, 466, y), fill=color, width=3)
    pen.ellipse((27, 0, 485, 43), fill="#475151", outline="#d9e1cf", width=5)
    pen.ellipse((45, 8, 467, 36), fill="#b0bab0", outline="#f2f6ed", width=2)
    pen.ellipse((214, 14, 303, 30), fill="#f9eedc", outline="#64736c", width=3)
    shine = ImageDraw.Draw(im)
    rng = random.Random(337)
    for _ in range(270):
        x, y = rng.randint(22, 490), rng.randint(113, 1013)
        if 90 < x < 428 and 152 < y < 998:
            continue
        r = rng.choice([2, 3, 4, 5, 7, 8])
        shine.arc((x-r, y-r, x+r, y+r+2), 15, 135, fill="#7f603f", width=2)
        shine.arc((x-r, y-r, x+r, y+r), 200, 287, fill="#fffce0", width=2)
    return im

def _badge():
    im = Image.new("RGBA", (184, 52))
    pen = ImageDraw.Draw(im)
    _rosette(pen, 26, 26, 23, INK, INK)
    _type(im, "SOLI", (116, 26), 40, INK, stroke=1.6, spacing=2)
    return im


@lru_cache(maxsize=3)
def backdrop(j):
    bg = _gradient(SIZE, [
        [(0, "#ffedab"), (.45, "#ffb658"), (1, "#f7573f")],
        [(0, "#b2f3d9"), (.55, "#56cab6"), (1, "#00686e")],
        [(0, "#ffead8"), (.65, "#ff865a"), (1, "#ff5244")]][j])
    d = ImageDraw.Draw(bg)
    sun_x, sun_y = [(350, 545), (370, 595), (342, 517)][j]
    for k in range(22, -1, -1):
        r = 277+k*3
        fill = [(255, 224+k//2, 143), (205-k*2, 245, 206), (255, 220, 169)][j]
        d.ellipse((sun_x-r, sun_y-r, sun_x+r, sun_y+r), fill=fill)
    for r in (361, 383):
        d.ellipse((sun_x-r, sun_y-r, sun_x+r, sun_y+r), outline=CREAM, width=2)
    _type(bg, f"CITRUS  /  0{j+1}", (662, 79), 20, INK, spacing=2, stroke=.4, align="right")
    d.line((56, 129, 664, 129), fill=INK, width=2)
    _type(bg, ["Sip the sun.", "Pink pomelo.", "Stay golden."][j], (360, 207), 78, INK, spacing=-.5, stroke=2)
    _type(bg, ["S O L I     /     S U M M E R", "F I Z Z    &    F R U I T", "S E R V E    C H I L L E D"][j],
          (360, 288), 18, INK, spacing=1, stroke=.5)
    return bg


def _paste_center(im, sprite, x, y):
    im.paste(sprite, (round(x-sprite.width/2), round(y-sprite.height/2)), sprite)


def _wave(im, phase, y, height, color, number):
    def curve(x):
        return int(y+height*math.sin(x/130+phase)+height*.38*math.cos(x/198-phase*.8))
    pts = [(x, curve(x)) for x in range(0, 724, 3)]
    p = ImageDraw.Draw(im)
    p.polygon(pts+[(721, 1280), (-1, 1280)], fill=color)
    p.line(pts, fill=CREAM, width=3)
    for i in range(14):
        x = (i*107+int(phase*12))%720
        d = 19+((41*i+number*50)%71)
        p.line((x, curve(x)+d, x+9+i%9, curve(x)+d), fill=CREAM, width=2)


def _bubbles(im, j, u, front):
    rand = random.Random(384+j+int(front)*67)
    d = ImageDraw.Draw(im, "RGBA")
    for _ in range(19 if front else 69):
        x0, base = rand.uniform(10, 710), rand.uniform(0, 760)
        x = round(x0+math.sin(base+u*7)*14)
        y = round(330+(base-u*rand.uniform(110, 490))%746)
        r = rand.choice([4, 6, 9, 11, 19, 22] if front else [3, 4, 6, 8, 13])
        if front and 170 < x < 550:
            continue
        d.ellipse((x-r, y-r, x+r, y+r), outline=(255, 249, 216, 154), width=2)
        d.arc((x-r+3, y-r+3, x+r-3, y+r-3), 203, 263, fill=CREAM, width=2)


def frame(j, i, count):
    u = i/(count-1)
    phase = math.tau*u
    im = backdrop(j).copy()
    _bubbles(im, j, u, False)
    _wave(im, phase*.63, 759, 27, ["#fc8055", "#1d968f", "#f96244"][j], 1)
    _wave(im, phase*.74+3.2, 869, 37, ["#e54d40", "#087577", "#da4534"][j], 2)
    _wave(im, phase*1.14, 996, 22, [INK, "#065960", INK][j], 3)
    _paste_center(im, fruit([383, 286, 385][j]).rotate(i*.36, Image.Resampling.BICUBIC),
                  [115, 593, 614][j]+21*math.sin(phase), [663, 650, 579][j]+37*math.cos(phase))
    height = round([612+35*math.cos(phase*.6), 561, 558+48*u][j])
    width = round(512*height/1120)
    angle = [17-12*u, 0, -5+9*u][j]
    move = 1-(1-u)**4
    x = [369+18*math.sin(phase*.5), 360, 356+17*math.cos(phase*.64)][j]
    y = [676+66*(1-move)+16*math.sin(phase), 610, 643+16*math.cos(phase)][j]
    obj = can().resize((width, height), Image.Resampling.LANCZOS)
    if angle:
        obj = obj.rotate(angle, Image.Resampling.BICUBIC, expand=True)
    shadow = Image.new("L", SIZE)
    shadow.paste(obj.getchannel("A"), (round(x-obj.width/2)+22, round(y-obj.height/2)+27))
    shadow = shadow.filter(ImageFilter.GaussianBlur(20)).point(lambda v: v*67//255)
    im.paste("#093634", (0,0,*SIZE), shadow)
    _paste_center(im, obj, x, y)
    _paste_center(im, fruit([219, 184, 260][j]).rotate(37-i*.73, Image.Resampling.BICUBIC),
                  [669, 88, 136][j]+18*math.cos(phase), [827, 806, 798][j]-22*math.sin(phase))
    _bubbles(im, j, u, True)
    d = ImageDraw.Draw(im)
    for k, (x0, y0) in enumerate([(136, 413), (564, 437), (168, 694), (595, 761)]):
        a = max(0, math.cos(phase*1.7+k*2.1))**3
        if a>.09:
            r = 3+int(a*23)
            d.polygon([(x0-r, y0), (x0-3, y0-3), (x0, y0-r-5), (x0+3, y0-3),
                       (x0+r, y0), (x0+3, y0+3), (x0, y0+r+5), (x0-3, y0+3)], fill=CREAM)
    _type(im, ["POMELO    /    SPARKLING", "FLOAT    /    330 mL", "S O L I    /    S P A R K L I N G"][j],
          (360, 1220), 18, CREAM, spacing=2, stroke=.5)
    return im

def mapping():
    assets = [dict(id="logo", path="03_keyframes/soli.png", use="render")]
    bindings = []
    for sid, _, _, _ in STORY:
        source = "take"+str(sid)
        assets.append(dict(id=source, path=f"04_clips/shot_{sid}.mp4", use="render"))
        layers = [dict(kind="image", id="brand", asset="logo", x=52, y=53),
                  dict(kind="caption", id="caption", text="$narration", x=82, y=1104, height=76,
                       width=556, font_size=37, paper=[255, 245, 207], ink=[7, 63, 66],
                       editable_y=sid==19, editable_text=sid==19)]
        protected = [dict(id="can", box=[216, 327, 504, 905], clearance_px=26)] if sid==19 else []
        bindings.append(dict(scene_id=sid, source=source, content="clean", layers=layers,
                             safe=[32, 32, 688, 1190], protected=protected, locked=sid!=19))
    transitions = [
        dict(id="rise", kind="ribbon_relay", left="s7", right="s19", overlap=12,
             outgoing=dict(center=[206., 310.], velocity=[18., -4.]),
             incoming=dict(center=[504., 308.], velocity=[17., 1.])),
        dict(id="return", kind="ribbon_relay", left="s19", right="s4", overlap=12,
             outgoing=dict(center=[523., 309.], velocity=[-20., -2.]),
             incoming=dict(center=[187., 298.], velocity=[-20., 1.])),
    ]
    # File mappings deliberately differ from storyboard order.
    return dict(schema_version=1, spec=dict(width=720, height=1280, fps=[25, 1], transition="relay"),
                expected_frames=250, transitions=transitions, budget=dict(max_encode_frames=124),
                assets=assets, bindings=list(reversed(bindings)))


def build(folder):
    # Only this fixture calls the existing V1 agents, with no scheduler/database and no dotenv.
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    from app.agents.base import AgentContext
    from app.agents.compose_agent import ComposeAgent
    from app.agents.review_agent import ReviewAgent
    from app.config import Settings
    from app.core.exporter import export_task_bundle
    from app.core.models import TaskRecord
    from app.core.output_layout import task_dirs

    root = Path(folder).resolve()
    root.mkdir(parents=True, exist_ok=False)
    dirs = task_dirs(root)
    tools = Media.discover()
    spec = Spec(width=720, height=1280, fps=[25, 1])
    _badge().save(dirs["keyframes"]/"soli.png")
    scenes, clips, prompts = [], [], []
    for j, (sid, n, title, narration) in enumerate(STORY):
        visual = f"SOLI 西柚气泡水的海边海报，金色罐身与漂浮的西柚。{title}"
        scenes.append(dict(scene_id=sid, title=title, visual=visual, narration=narration, duration_s=n/25))
        prompts.append(dict(scene_id=sid, image_prompt=visual, video_prompt="SOLI 西柚气泡水与波浪和气泡一起轻轻浮动"))
        clip = dirs["clips"]/f"shot_{sid}.mp4"
        keyframe = dirs["keyframes"]/f"scene_{sid}_clean.png"
        frame(j, 0, n).save(keyframe)
        tools.encode(clip, (frame(j, i, n) for i in range(n)), spec)
        clips.append(dict(scene_id=sid, provider="local-pillow", keyframe_path=str(keyframe),
                          clip_path=str(clip), duration_s=n/25))
    ctx = AgentContext(task_id=root.name, topic="SOLI", product_info="西柚气泡水",
                       settings=Settings(output_dir=root.parent),
                       artifacts=dict(storyboard=dict(topic="SOLI · 西柚气泡水", scenes=scenes),
                                      prompts=dict(topic="SOLI", prompts=prompts), generation=dict(clips=clips)))
    result = ReviewAgent().run(ctx)
    if not result.ok or not result.output["passed_all"]:
        raise ValueError(result.output or result.error)
    ctx.artifacts["review_report"] = result.output
    ctx.artifacts["scene_states"] = {str(s["scene_id"]): "ACCEPTED" for s in scenes}
    composed = ComposeAgent().run(ctx)
    if not composed.ok:
        raise ValueError(composed.error)
    ctx.artifacts["compose"] = composed.output
    task = TaskRecord(id=root.name, topic="SOLI · 西柚气泡水", product_info="西柚气泡水",
                      status="SUCCEEDED", artifacts=ctx.artifacts)
    export_task_bundle(task, root)
    write_json(root/"task.json", task.model_dump())
    write_json(root/"media-map.json", mapping())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    build(parser.parse_args().out)
