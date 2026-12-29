"""RIVO / Alpine, an original offline motion study. All creative choices live here."""
from __future__ import annotations

import hashlib
import math
import random
import uuid
from functools import lru_cache

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageFont

from ..models import Budget, Layer, Project, Protected, Scene, Spec

SPEC = Spec(width=720, height=1280, fps=[25, 1])
MARK = [300, 550, 420, 630]
SAFE = [48, 64, 672, 1160]
INK = "#092e34"
PAPER = "#e3fd68"
WHITE = "#fff9e8"
FONT_SOURCE = "Pillow / ImageFont.load_default / Aileron Regular"
SCENES = [("s01", 75), ("s02", 200), ("s03", 100)]
REQUEST = dict(schema_version=1, base_revision="r0001", operation="move_layer_y",
               scene_id="s02", layer_id="capacity", expected_y=960, requested_y=560,
               resolution="nearest_safe")


@lru_cache(maxsize=64)
def _font(size):
    return ImageFont.load_default(size=size)


def _type(image, text, xy, size, color, *, spacing=0, stroke=0, align="center"):
    """Supersampled, optically centred lettering, independent of system fonts."""
    font = _font(size * 3)
    widths = [font.getlength(ch) for ch in text]
    width = math.ceil(sum(widths) + (len(text)-1)*spacing*3) + size*2
    mask = Image.new("L", (width, size*6))
    draw = ImageDraw.Draw(mask)
    x = size
    for char, advance in zip(text, widths):
        draw.text((round(x), size), char, font=font, fill=255, stroke_width=round(3*stroke))
        x += advance + spacing*3
    mask = mask.crop(mask.getbbox())
    mask = mask.resize((round(mask.width/3), round(mask.height/3)), Image.Resampling.LANCZOS)
    x = round(xy[0] - mask.width * {"center": .5, "left": 0, "right": 1}[align])
    image.paste(color, (x, round(xy[1]-mask.height/2), x+mask.width, round(xy[1]-mask.height/2)+mask.height), mask)


def _gradient(size, stops, horizontal=False):
    """Piecewise-linear colour ramps for the enamel, machined metal and sky."""
    length = size[0] if horizontal else size[1]
    stops = [(p, ImageColor.getrgb(c)) for p, c in stops]
    pixels = []
    k = 1
    for i in range(length):
        t = i / (length-1)
        while stops[k][0] < t:
            k += 1
        a, c0 = stops[k-1]
        b, c1 = stops[k]
        pixels.append(tuple(round(x+(y-x)*(t-a)/(b-a)) for x, y in zip(c0, c1)))
    line = Image.new("RGB", (length, 1) if horizontal else (1, length))
    line.putdata(pixels)
    return line.resize(size)


def _emblem(image, center, width, color):
    """Twin mountain ridges cut from a single ribbon."""
    mask = Image.new("L", (360, 156))
    d = ImageDraw.Draw(mask)
    d.polygon([(0, 156), (107, 14), (166, 95), (232, 0), (360, 156),
               (303, 156), (234, 72), (176, 156), (151, 156), (107, 95),
               (59, 156)], 255)
    d.ellipse((147, 2, 181, 36), fill=255)
    height = round(width*156/360)
    mask = mask.resize((width, height), Image.Resampling.LANCZOS)
    l, t = center[0]-width//2, center[1]-height//2
    image.paste(color, (l, t, l+width, t+height), mask)


def card():
    img = Image.new("RGB", (528, 80), PAPER)
    _type(img, "500 mL", (264, 40), 54, INK, spacing=.5, stroke=1.35)
    d = ImageDraw.Draw(img)
    for side in (1, -1):
        for i in range(12):
            x = 264 + side*(124+i*10)
            length = 14 if i % 5 == 0 else 6
            d.rectangle((x-1, 40-length, x, 40+length), fill=INK)
    return img


def _bottle():
    """Build at 2x. Shaped masks keep the rim, cap, barrel and foot independently lit."""
    img = Image.new("RGBA", (648, 1764))
    mask = Image.new("L", img.size)
    def section(rect, ramp, radius, crown=0):
        x0, y0, x1, y1 = [2*v for v in rect]
        surface = _gradient((x1-x0, y1-y0), ramp, True)
        m = Image.new("L", surface.size)
        w, h = m.size
        d = ImageDraw.Draw(m)
        d.rounded_rectangle((0, 0, w-1, h-1), 2*radius, fill=255)
        if crown:
            d.rectangle((0, crown*2, w-1, h-crown*2), 255)
            d.ellipse((0, 0, w-1, crown*4), 255)
            d.ellipse((0, h-crown*4-1, w-1, h-1), 255)
        img.paste(surface, (x0, y0), m)
        mask.paste(255, (x0, y0, x1, y1), m)

    metal = [(0, "#2e4849"), (.016, "#fff9df"), (.07, "#829795"), (.18, "#fffbdb"),
             (.32, "#adbcad"), (.48, "#627674"), (.62, "#c8d6c2"), (.79, "#344548"),
             (.91, "#6c8883"), (.976, "#e8f6d9"), (1, "#31484d")]
    rubber = [(0, "#4e7166"), (.03, "#142d2f"), (.23, "#293f3f"), (.52, "#0e2427"),
              (.85, "#081a20"), (.97, "#1f3434"), (1, "#628278")]
    green = [(0, "#acd2ac"), (.012, "#508f80"), (.06, "#235a53"), (.18, "#36796e"),
             (.28, "#2d7066"), (.43, "#1e5b56"), (.68, "#104641"), (.85, "#093635"),
             (.956, "#10423e"), (.99, "#387863"), (1, "#8ea988")]
    cap = [(0, "#92ad92"), (.025, "#0d2428"), (.16, "#304a48"), (.3, "#2e4746"),
           (.52, "#1a3030"), (.82, "#0b1d21"), (.96, "#192d2d"), (1, "#5a7768")]
    section((14, 792, 310, 880), rubber, 28)
    section((12, 787, 312, 868), metal, 27)
    section((32, 120, 292, 189), green, 14)
    section((11, 146, 313, 862), green, 38)
    section((33, 111, 291, 158), metal, 6, 7)
    section((28, 95, 296, 144), rubber, 8, 6)
    section((22, 88, 302, 135), metal, 12, 7)
    section((22, 68, 302, 126), cap, 12, 6)
    section((21, 6, 303, 115), cap, 17, 11)
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse((49, 4, 599, 57), "#536e65")
    d.ellipse((54, 6, 594, 53), "#253e3b")
    d.ellipse((72, 11, 576, 49), "#1c3233")
    d.arc((62, 8, 585, 50), 2, 160, "#668175", 2)
    d.arc((47, 8, 601, 60), 21, 153, "#88a696", 2)
    d.arc((42, 214, 606, 234), 0, 180, "#061d20", 6)
    d.arc((46, 208, 602, 231), 0, 180, "#536660", 2)
    for i in range(83):
        theta = (i+1)/84*math.pi
        x, s = round(324-277*math.cos(theta)), math.sin(theta)
        top, bottom = round(49+24*s), round(173+20*s)
        d.rounded_rectangle((x, top, x+max(1, int(7*s)), bottom), 3, fill="#0d2425")
        if s > .2:
            d.line((x+1, top+2, x+1, bottom-2), fill="#48635b", width=2)
    # Lime alignment stripe on the grip and a single machined joint.
    d.rounded_rectangle((304, 80, 344, 185), 4, fill="#112528")
    d.rounded_rectangle((319, 91, 329, 161), 4, fill=PAPER)
    d.arc((49, 270, 598, 316), 0, 180, "#132d2c", 5)
    d.arc((40, 300, 607, 362), 210, 324, "#639689", 3)
    d.arc((33, 1543, 615, 1654), 5, 174, "#0c3836", 3)
    d.arc((33, 1546, 615, 1659), 9, 174, "#467169", 2)
    for i in range(13):
        y = 1090+i*29
        d.rounded_rectangle((302 if i%4 == 0 else 315, y, 346 if i%4 == 0 else 333, y+3),
                            1, fill="#78a28a" if i%4 == 0 else "#578573")
    _type(img, "A L P I N E    /    0 1", (324, 1548), 22, "#96b5a0", stroke=.3)
    _emblem(img, (324, 707), 178, PAPER)
    _type(img, "RIVO", (324, 782), 51, PAPER, spacing=10, stroke=1.8)
    img.putalpha(mask)
    return img


def _mountains(points, color, seed, *, trees=False, shade=None):
    """Seeded ridgelines run beyond the crop for a continuous parallax pan."""
    rng = random.Random(seed)
    img = Image.new("RGBA", (976, 1360))
    d = ImageDraw.Draw(img)
    ridges = []
    for (a, b), (c, e) in zip(points, points[1:]):
        for x in range(a, c, 2):
            u = (x-a)/(c-a)
            y = b+(e-b)*u + 5*math.sin(x/12+seed) + 2*math.sin(x/4) + rng.uniform(-3, 3)
            ridges.append((x+128, round(y)))
    d.polygon(ridges+[(976, 1360), (0, 1360)], fill=color)
    if shade:
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            if y0 < y1:
                d.polygon([(x0+130, y0+6), (x1+128, y1+8), (x1+65, y1+52),
                           (x0+155, y0+77), (x0+164, y0+80)], shade)
    if trees:
        for x, y in ridges:
            if rng.random() > .4:
                continue
            h = rng.randint(8, 59)
            d.line((x, y-h, x, y+8), color, 1)
            for k in range(3):
                w = h*(.04+.032*k)
                t = y-h+h*.23*k
                d.polygon([(x, t), (x-w, t+.56*h), (x+w, t+.56*h)], color)
    return img


def _glint(width, height, intensity, slope):
    # Leave room for the Gaussian tail so a moving strip never exposes a vertical seam.
    pad = math.ceil(width*.28)
    m = Image.new("L", (width+2*pad, height))
    d = ImageDraw.Draw(m)
    d.polygon([(pad, 0), (pad+width-slope, 0), (pad+width, height), (pad+slope, height)],
              fill=intensity)
    return m.filter(ImageFilter.GaussianBlur(width*.09))


class Alpine:
    def __init__(self):
        self.product = _bottle()
        self.day = _gradient(SPEC.size, [(0, "#72b7b4"), (.33, "#cce4cb"),
                                         (.61, "#ffe5ab"), (1, "#ffc78a")])
        self.dawn = _gradient(SPEC.size, [(0, "#102e37"), (.27, "#20555a"),
                                          (.54, "#9bbdb2"), (.72, "#ffd79b"), (1, "#ffd79b")])
        self.sun = Image.new("RGBA", (580, 580))
        ImageDraw.Draw(self.sun).ellipse((1, 1, 578, 578), fill=WHITE)
        self.sun = self.sun.resize((290, 290), Image.Resampling.LANCZOS)
        self.bands = _glint(946, 1280, 74, 482)
        self.planes = [
            _mountains([(-128, 630), (-50, 680), (110, 521), (274, 695), (433, 570),
                        (520, 659), (648, 489), (759, 610), (850, 490)],
                       "#a0bcac", 10, shade="#8aafa2"),
            _mountains([(-128, 674), (165, 755), (301, 673), (430, 840), (682, 624), (850, 711)],
                       "#68998e", 7, shade="#5a8980"),
            _mountains([(-128, 661), (80, 795), (435, 1034), (648, 839), (850, 793)],
                       "#386d66", 3, trees=True),
            _mountains([(-128, 888), (42, 1032), (350, 1103), (850, 747)], "#1a514e", 4, trees=True),
            _mountains([(-128, 904), (200, 1077), (492, 1089), (850, 1044)], "#102f34", 6),
        ]
        self.brand = Image.new("RGBA", SPEC.size)
        _emblem(self.brand, (89, 92), 74, INK)
        _type(self.brand, "RIVO", (146, 92), 40, INK, align="left", spacing=5, stroke=1.4)
        _type(self.brand, "ALPINE   /   01", (665, 92), 19, INK, spacing=2, align="right", stroke=.4)
        ImageDraw.Draw(self.brand).line((52, 143, 668, 143), fill=INK, width=1)
        self.caption = Image.new("RGBA", SPEC.size)
        _type(self.caption, "INSULATED  BOTTLE", (360, 1182), 20, WHITE, spacing=5, stroke=.25)
        self.lead = Image.new("RGBA", SPEC.size)
        _emblem(self.lead, (92, 99), 80, PAPER)
        _type(self.lead, "RIVO", (155, 99), 44, PAPER, align="left", spacing=5, stroke=1.4)
        _type(self.lead, "First light.", (47, 258), 122, WHITE, align="left", spacing=-1.6, stroke=2.1)
        _type(self.lead, "ALPINE   /   TRAIL SERIES", (54, 365), 21, WHITE, align="left", spacing=4, stroke=.35)
        self.end = Image.new("RGBA", SPEC.size)
        _type(self.end, "Take the trail.", (360, 247), 86, INK, spacing=-1.2, stroke=1.85)
        d = ImageDraw.Draw(self.end)
        d.rounded_rectangle((180, 1111, 540, 1197), 43, fill=PAPER)
        _type(self.end, "Explore RIVO", (326, 1153), 33, INK, stroke=.85)
        d.line((460, 1154, 494, 1154), INK, 4)
        d.line([(480, 1140), (494, 1154), (480, 1168)], INK, 4, joint="curve")

    def background(self, scene, t):
        img = (self.dawn if scene == "s01" else self.day).copy()
        u = t*t*(3-2*t)
        if scene == "s01":
            sun, delta = (454, 515-round(100*u)), 70
        elif scene == "s02":
            sun, delta = (399+round(46*t), 404-round(135*t)), 8
        else:
            sun, delta = (60+round(24*t), 357-round(36*u)), -50
        img.paste(self.sun, sun, self.sun)
        offset = round(-1058 + 1030*t)
        img.paste(WHITE, (offset, 0, offset+self.bands.width, 1280), self.bands)
        for i, plane in enumerate(self.planes):
            x = -128 + round((t-.5)*(i+1)*27)
            img.paste(plane, (x, delta), plane)
        return img

    def frames(self, scene_id, length):
        if scene_id == "s01":
            bottle = self.product.rotate(15, resample=Image.Resampling.BICUBIC, expand=True)
            shine = _glint(373, 1000, 124, 195)
        elif scene_id == "s02":
            bottle = self.product.resize((324, 882), Image.Resampling.LANCZOS)
            shine = _glint(112, 882, 38, 52)
        else:
            bottle = self.product.resize((250, 681), Image.Resampling.LANCZOS)
            shine = _glint(142, 730, 46, 85)
        for i in range(length):
            t = i/(length-1)
            u = 1-(1-t)**3
            img = self.background(scene_id, t)
            if scene_id == "s01":
                pos = (-85+round(118*u), 710-round(154*u))
                img.paste(self.lead, (0, round(24*(1-u))), self.lead)
                sweep = round(1060*t-230)
                subject = bottle
            elif scene_id == "s02":
                img.paste(self.brand, (0, 0), self.brand)
                img.paste(self.caption, (0, 0), self.caption)
                pos = (198, 220)
                sweep = round(-99+405*(.5-.5*math.cos(t*2*math.pi)))
                subject = bottle
            else:
                img.paste(self.brand, (0, 0), self.brand)
                pos = (360, 728-round(u*43)-round(7*math.sin(t*math.tau)))
                angle = -14+9*u+1.5*math.sin(t*math.tau)
                subject = bottle.rotate(angle, Image.Resampling.BICUBIC, expand=True)
                pos = pos[0]-subject.width//2, pos[1]-subject.height//2
                sweep = round(450*t-91)
            if scene_id != "s01":
                shadow = Image.new("L", (500, 120))
                ImageDraw.Draw(shadow).ellipse((40, 33, 460, 89), fill=155 if scene_id == "s02" else 95)
                shadow = shadow.filter(ImageFilter.GaussianBlur(16))
                y = 1094 if scene_id == "s02" else 1062
                img.paste("#001318", (110, y-60, 610, y+60), shadow)
            light = Image.new("L", subject.size)
            light.paste(shine, (sweep - round(shine.width*.18), 0))
            if scene_id == "s02":
                # Keep the entire label flat and still. Fade light off the centre of the barrel.
                blank = Image.new("L", subject.size, 255)
                ImageDraw.Draw(blank).rectangle((74, 289, 250, 449), fill=0)
                light = ImageChops.multiply(light, blank.filter(ImageFilter.GaussianBlur(10)))
            alpha = subject.getchannel("A")
            img.paste(subject, pos, alpha)
            img.paste("#fffed5", (*pos, pos[0]+subject.width, pos[1]+subject.height),
                      ImageChops.multiply(light, alpha))
            if scene_id == "s03":
                img.paste(self.end, (0, round((1-u)*16)), self.end)
            yield img

    def project(self, plates, caption, mark):
        scenes = [Scene(id=sid, length=length, plate=plates[sid], safe=SAFE) for sid, length in SCENES]
        detail = scenes[1]
        detail.locked = False
        detail.protected = [Protected(id="cup_mark", box=MARK, clearance_px=24, reference=mark,
                                      ink=list(ImageColor.getrgb(PAPER)))]
        detail.layers = [Layer(id="capacity", x=96, y=960, width=528, height=80, editable_y=True,
                               glyph_box=[153, 9, 375, 71], ink=list(ImageColor.getrgb(INK)),
                               paper=list(ImageColor.getrgb(PAPER)), card=caption, text="500 mL")]
        return Project(project_id="p"+uuid.uuid4().hex, title="RIVO / Alpine", spec=SPEC, scenes=scenes,
                       font_source=FONT_SOURCE, font_sha256=hashlib.sha256(_font(54).font_bytes).hexdigest(),
                       budget=Budget(max_encode_frames=detail.length))


def build(render):
    art = Alpine()
    plates = {sid: render.plate(sid, SPEC, art.frames(sid, length), "RIVO / procedural alpine v1")
              for sid, length in SCENES}
    caption = render.image(card(), "card", FONT_SOURCE)
    mark = render.image(next(art.frames("s02", 200)).crop(MARK), "reference", "RIVO / approved mark")
    return art.project(plates, caption, mark)
