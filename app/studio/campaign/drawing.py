"""The neutral Workbench motion design. Standalone Pillow, no Studio imports.

This same file is part of the editor handoff in both trials. It knows nothing
about approvals, dependencies, previous versions, defects, audits or encoding.
Coordinates count pixels in the target canvas, intervals are half-open.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

SIZES = {"v": (720, 1280), "s": (960, 960)}
SHOTS = ("open", "detail", "offer")
VARIANTS = tuple(f"{letter}-{shape}" for letter in "ABC" for shape in SIZES)
LANCZOS = Image.Resampling.LANCZOS
PI = math.pi


def ease(t):
    t = min(1., max(0., t))
    return t*t*(3-2*t)


def box(x, y, w, h):
    x, y = round(x), round(y)
    return x, y, x+w, y+h


def centered(x, y, w, h):
    return box(x-w/2, y-h/2, w, h)


def position(bounds):
    return bounds[0], bounds[1]


def place(frame, sprite, at):
    frame.paste(sprite, position(at), sprite.getchannel("A"))


def halo(im, center, radius, color, opacity, falloff=2):
    mask = ImageOps.invert(Image.radial_gradient("L"))
    mask = mask.point([round(opacity*(max(0, (i-78)/177))**falloff) for i in range(256)])
    bounds = centered(*center, *radius)
    im.paste(color, bounds, mask.resize(radius, Image.Resampling.BICUBIC))


def grid(image, y, color, gap, tilt=0):
    w, h = image.size
    d = ImageDraw.Draw(image)
    for x in range(-w, w*2, gap):
        d.line((x, y, x+tilt, h), fill=color)
    for v in range(y, h, gap):
        d.line((0, v, w, v), fill=color)


def ring(draw, xy, rx, ry, color, width=1, start=0, end=360):
    x, y = xy
    draw.arc((x-rx, y-ry, x+rx, y+ry), start, end, fill=color, width=width)


def orbit(draw, center, rx, ry, angle, radius, color):
    x = round(center[0]+rx*math.cos(angle))
    y = round(center[1]+ry*math.sin(angle))
    draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=color)


@dataclass(frozen=True)
class Layout:
    variant: str
    shot: str
    at: int
    length: int
    offset: int = 0
    price: str = ""
    dock: str = "left"

    @property
    def size(self):
        return SIZES[self.variant[-1]]

    @property
    def square(self):
        return self.variant[-1] == "s"

    @property
    def progress(self):
        return self.at/(self.length-1)

    @property
    def style(self):
        return self.variant[0] if self.shot == "open" else self.shot

    @property
    def crop(self):
        return centered(self.size[0]//2, self.size[1]//2, 720, 960)

    @property
    def center(self):
        w, h = self.size
        return w//2, h//2


class Artwork:
    """Load the approved raw photo once. Only uniform camera scale and translation."""

    def __init__(self, manifest, paths):
        self.doc = manifest
        self.brand, self.facts = manifest["brand"], manifest["facts"]
        self.paths = {k: Path(p) for k, p in paths.items()}
        self.cache = {}
        self.ink, self.paper = self.brand["background"], self.brand["paper"]
        self.lime, self.hot = self.brand["accent"], self.brand["highlight"]
        with Image.open(self.paths[self.brand["logo"]]) as logo:
            self.logo = logo.convert("RGBA").resize((192, 52), LANCZOS)
        with Image.open(self.paths[self.facts["photo"]]) as source:
            mask = Image.new("L", source.size)
            ImageDraw.Draw(mask).polygon([tuple(p) for p in self.facts["outline"]], fill=255)
            self.origin = mask.getbbox()
            self.photo = source.convert("RGB").crop(self.origin)
            self.alpha = mask.filter(ImageFilter.GaussianBlur(.75)).crop(self.origin)
        self.name = self.facts["product"]+" "+self.facts["model"]
        self.prices = {p["id"]: p for p in self.facts["prices"]}

    @classmethod
    def from_folder(cls, manifest, folder):
        return cls(manifest, {k: Path(folder)/a["path"] for k, a in manifest["assets"].items()})

    def layout(self, variant, shot, at, *, offset=0, price=None, dock="left"):
        return Layout(variant, shot, at, self.doc["lengths"][SHOTS.index(shot)], offset,
                      price or self.doc["price_id"], dock)

    def _font(self, kind, size, weight):
        key = "font", kind, size, weight
        if key not in self.cache:
            font = ImageFont.truetype(str(self.paths[self.brand["fonts"][kind]]), size)
            try:
                axes = font.get_variation_axes()
            except OSError:
                axes = []
            if axes:
                axis = axes[0]
                font.set_variation_by_axes([max(axis["minimum"], min(weight, axis["maximum"])),
                                            *[a["default"] for a in axes[1:]]])
            self.cache[key] = font
        return self.cache[key]

    def text(self, value, size, color, width=630, weight=700, kind=None):
        key = "text", value, size, color, width, weight, kind
        if key in self.cache:
            return self.cache[key]
        kind = kind or ("latin" if value.isascii() else "copy")
        font = self._font(kind, size, weight)
        left, top, right, bottom = font.getbbox(value)
        if right-left > width:
            size = max(1, int(size*width/(right-left)))
            font = self._font(kind, size, weight)
            left, top, right, bottom = font.getbbox(value)
        im = Image.new("RGBA", (max(1, right-left), max(1, bottom-top)))
        ImageDraw.Draw(im).text((-left, -top), value, fill=color, font=font)
        self.cache[key] = im.crop(im.getbbox()) if im.getbbox() else im
        return self.cache[key]

    def _bench(self, image, view):
        """Perspective bench, animated oscilloscope and cable. Artwork stays behind the board."""
        w, h = view.size
        x, y = view.center
        high = y-211
        d = ImageDraw.Draw(image)
        d.rectangle((0, high+175, w, h), "#1E6263")
        grid(image, high+175, "#297173", 38, -255)
        halo(image, (x, y+82), (1320, 980), "#48BFA6", 159)
        d.polygon([(x-250, y-125), (x+235, y-125), (x+370, y+220), (x-420, y+220)], "#17575A")
        d.line([(x-410, y+205), (x+338, y+205), (x+237, y-108)], "#81D9BC", 2)
        for i in range(-36, 35):
            height = 12 if i % 5 == 0 else 6
            d.line((x+10*i, y+201, x+10*i, y+201-height), "#72D6AF", 2)
        for side in (-1, 1):
            wire = [(x+side*round(271+147*math.sin(k*.025)), y-121+k*2) for k in range(145)]
            for shift, size, color in [(7, 22, "#1C4645"), (0, 17, "#0F3032"), (-4, 3, "#436A61")]:
                d.line([(a, b+shift) for a, b in wire], color, size)
            a, b = wire[-1]
            d.rounded_rectangle((a-17, b-14, a+17, b+14), 7, "#0D282C")
            d.rounded_rectangle((a-12, b-6, a+12, b+6), 4, "#DBB37B")
        # A small desktop monitor, with the outer casing deliberately extending past the mat.
        d.rounded_rectangle((x-320, high-28, x+320, high+148), 26, "#082B32")
        d.rounded_rectangle((x-318, high-33, x+318, high+139), 24, "#BED8CC")
        d.rounded_rectangle((x-301, high-16, x+301, high+117), 13, "#102B32")
        for i in range(-13, 14):
            d.line((x+20*i, high-6, x+20*i, high+109), "#1B4244")
        for i in range(6):
            d.line((x-281, high+i*20, x+281, high+i*20), "#1B4244")
        d.ellipse((x+264, high+18, x+275, high+29), self.hot)
        for k in range(4):
            d.rounded_rectangle((x-279+16*k, high+2, x-269+16*k, high+9), 3, self.lime)

    def background(self, v):
        key = "set", v.style, v.size
        if key in self.cache:
            return self.cache[key].copy()
        w, h = v.size
        x, y = v.center
        color = {"A": self.ink, "B": self.paper, "C": "#102F33", "detail": "#082728",
                 "offer": self.lime}[v.style]
        im = Image.new("RGB", v.size, color)
        d = ImageDraw.Draw(im)
        if v.style == "A":
            halo(im, (x-116, y+5), (1470, 1710), "#188A6A", 210)
            halo(im, (x+414, y+110), (800, 1120), "#87F65B", 117)
            for i in range(0, 25, 2):
                ring(d, (x, y+15), 295+i*8, 238+i*6, "#266C56")
        elif v.style == "B":
            halo(im, (x, y), (1320, 1090), "#FFBD7D", 230)
            r = 256 if v.square else 267
            d.ellipse((x-r, y+5-r, x+r, y+5+r), self.hot)
            for i in range(4):
                ring(d, (x, y+5), 285+i*14, 284+i*14, "#FDB072")
        elif v.style == "C":
            self._bench(im, v)
        elif v.style == "detail":
            halo(im, (x-42, y+28), (1400, 1180), "#126065", 242)
            for i in range(-12, 13):
                for j in range(-9, 10):
                    if i*i+j*j > 23:
                        a, b = x+i*35, y+j*34
                        d.ellipse((a, b, a+2, b+2), "#42726C")
        else:
            halo(im, (x, y+170), (1434, 1198), "#FFFECE", 230)
            for i in range(5):
                ring(d, (x, y+46), 265+i*57, 161+i*15, "#B7DF59", 2)
        self.cache[key] = im
        return im.copy()

    def _lights(self, im, v):
        t = v.progress
        x, y = v.center
        d = ImageDraw.Draw(im)
        if v.style == "C":
            for idx, color in enumerate(("#368A76", self.lime)):
                wave = [(x+j, y-159+round(35*math.sin(j/38+14*t+.6*idx)*math.cos(j/75)))
                        for j in range(-272, 272)]
                d.line(wave, color, width=4, joint="curve")
        elif v.style == "A":
            angle = t*65-88
            for i in (-1, 1):
                arc = angle + (180 if i < 0 else 0)
                ring(d, (x, y+15), 327, 262, self.lime, 3, arc-40, arc)
                orbit(d, (x, y+15), 327, 262, arc*PI/180, 9, self.lime)
        elif v.style == "B":
            for i in range(60):
                a = i*PI/30+t*.45
                r = 289 if i % 5 else 305
                d.line((x+280*math.cos(a), y+5+280*math.sin(a),
                        x+r*math.cos(a), y+5+r*math.sin(a)), "#CC541B", 3 if i % 5 == 0 else 1)
        elif v.style == "detail":
            # One light pass for all detail shots. The product is composited downstream.
            angle = -2.7+t*3.5
            halo(im, (x+330*math.sin(angle), y+145*math.cos(angle)), (890, 780),
                 "#9DFC8F", 178, 2.4)
            for i in range(3):
                ring(d, (x, y+42), 312+15*i, 174+17*i, "#77AE82", width=2)
            for i in (0, PI):
                orbit(d, (x, y+42), 342, 208, angle+i, 8, self.lime)
        else:
            for i in range(2):
                orbit(d, (x, y+46), 322, 176, -2.5+t*1.85+i*PI, 9, self.ink)

    def product_bounds(self, v):
        x, y = v.center
        t = v.progress
        aspect = self.photo.height/self.photo.width
        target = min(622 if v.square else 616, 407/aspect)
        if v.style == "A":
            width = target*(.71+.29*ease(t/.55)+.03*math.sin(PI*t))
            y += 20+38*(1-ease(t/.56))+10*math.cos(t*PI)
        elif v.style == "B":
            zoom = 1-ease((t-.19)/.57)
            width = target*(.97+1.66*zoom)
            x += (.5-(self.facts["focus"][0]-self.origin[0])/self.photo.width)*width*zoom
            y += 8+(.5-(self.facts["focus"][1]-self.origin[1])/self.photo.height)*width*aspect*zoom
        elif v.style == "C":
            width = min(552 if v.square else 562, 339/aspect)*(.87+.13*ease(t))
            y += 76-10*ease(t)
        elif v.style == "detail":
            width = target*(.96+.055*math.sin(PI*t))
            y += 34+11*math.cos(t*PI)
        else:
            width = target*(.91+.045*ease(t/.55))
            y += -10+14*math.cos(t*PI)
        return centered(x, y, round(width), round(width*aspect))

    def landmark(self, v):
        region = self.product_bounds(v)
        scale = (region[2]-region[0])/self.photo.width
        return tuple(round(region[i%2]+(coord-self.origin[i%2])*scale)
                     for i, coord in enumerate(self.facts["landmark"]))

    def sprites(self, v):
        """Independent overlay layers, returned as {name: (bounds, RGBA)}."""
        output = {}
        left, top, right, bottom = v.crop
        x, y = v.center
        square = v.square
        edge = 42 if square else 44
        header = top+(46 if square else 38)
        dark = v.style in ("B", "offer")
        main, accent = (self.ink, self.ink) if dark else (self.paper, self.lime)

        def add(name, sprite, a, b, align="center"):
            sx = {"center": a-sprite.width/2, "right": a-sprite.width, "left": a}[align]
            output[name] = box(sx, b-sprite.height/2, *sprite.size), sprite

        add("logo", self.logo, left+edge if v.dock == "left" else x,
            header+26, "left" if v.dock == "left" else "center")
        if v.shot != "offer":
            label = self.facts["category"] if v.shot == "open" else self.name
            add("category", self.text(label, 20 if v.shot == "open" else 23, main, 355),
                right-edge, header+26, "right")
        if v.shot == "open":
            lift = 21*(1-ease(v.progress/.27))
            title = self.text(self.facts["hooks"][v.style], 66 if square else 71, main, 618, 850)
            if v.style == "C":
                add("headline", title, x, top+162+.4*lift)
            else:
                add("headline", title, x, top+171+.55*lift)
            add("name", self.text(self.name, 48 if square else 52, main, 615),
                x, bottom-(141 if square else 138))
            sub = self.facts["descriptor"]+"    /    "+self.facts["capacity"]
            add("descriptor", self.text(sub, 25, accent, 564, 630), x, bottom-74)
        elif v.shot == "detail":
            unit, detail, benefit = self.facts["approved_claims"]
            gap = 26
            metric = self.text(detail, 101 if square else 108, accent, 353)
            label = self.text(unit, 42 if square else 45, main, 240)
            start = x-(metric.width+label.width+gap)/2
            add("spec", metric, start, top+195, "left")
            add("feature", label, start+metric.width+gap, top+201, "left")
            cap = self.facts["capacity"]+" 内存   ·   "+benefit
            add("caption", self.text(cap, 36 if square else 38, main, 605, 650),
                x, bottom-(99 if square else 85)+v.offset)
        else:
            price = self.prices[v.price]
            add("name", self.text(self.name, 57 if square else 60, main, 630), x, top+176)
            description = self.facts["descriptor"]+"    /    "+self.facts["capacity"]
            add("descriptor", self.text(description, 25, main, 590, 620), x, top+242)
            # The amount, currency, effective month and tagline are separate, auditable layers.
            yprice = bottom-152 if square else bottom-146
            amount = self.text(str(price["amount"]), 118, main, 225)
            usd = self.text("US$", 37, main, 80)
            start = right-edge-amount.width-usd.width-10 if square else left+edge
            add("currency", usd, start, yprice+26, "left")
            add("amount", amount, start+usd.width+10, yprice, "left")
            date = price["effective"].replace("-", ".")+"  历史定价"
            add("edition", self.text(date, 25, main, 305, 600), right-edge if square else left+edge,
                bottom-58, "right" if square else "left")
            add("headline", self.text(self.facts["headline"], 42 if square else 45, main, 293, 790),
                left+edge if square else right-edge, yprice+10, "left" if square else "right")
        return output

    def boxes(self, v):
        return {**{k: tuple(bounds) for k, (bounds, _) in self.sprites(v).items()},
                "product": self.product_bounds(v), "mark": self.landmark(v)}

    def _object(self, im, v):
        bounds = self.product_bounds(v)
        x, y, right, bottom = bounds
        size = right-x, bottom-y
        cache = "photo", size
        if self.cache.get("last_size") != cache:
            rgb = self.photo.resize(size, Image.Resampling.BICUBIC)
            mask = self.alpha.resize(size, LANCZOS)
            self.cache.update(last_size=cache, rgb=rgb, mask=mask)
        rgb, mask = self.cache["rgb"], self.cache["mask"]
        if v.style == "B":
            # Reserved portrait aperture for the macro shot, no typography under the photo.
            area = (0, v.crop[1]+246, im.width, v.crop[3]-213)
            panel = im.crop(area)
            panel.paste(rgb, (x, y-area[1]), mask)
            if "lens" not in self.cache or self.cache["lens"].size != panel.size:
                lens = Image.new("L", panel.size)
                ImageDraw.Draw(lens).rounded_rectangle(
                    centered(panel.width/2, panel.height/2, min(im.width-36, 790), panel.height),
                    132, 255)
                self.cache["lens"] = lens
            im.paste(panel, position(area), self.cache["lens"])
            return
        shadow = (round(size[0]*1.35), round(size[1]*.64))
        halo(im, (v.center[0], bottom-12), shadow, "#011820", 175 if v.style == "C" else 126)
        if v.style == "A" and v.progress < .57:
            expanded = ImageOps.expand(mask, border=24)
            glow = expanded.resize((expanded.width//4, expanded.height//4)).filter(ImageFilter.GaussianBlur(2))
            stroke = expanded.filter(ImageFilter.MaxFilter(7))
            origin = (x-24, y-24, right+24, bottom+24)
            im.paste(self.lime, origin, glow.resize(expanded.size))
            im.paste(self.lime, origin, stroke)
            # A diagonal aperture uncovers the source photo. It never bends the product.
            t = ease((v.progress-.085)/.42)
            if t < 1:
                matte = Image.new("L", (160, 112))
                a = round(270*t)-30
                ImageDraw.Draw(matte).polygon([(0, 0), (a, 0), (a-51, 112), (0, 112)], 255)
                reveal = matte.filter(ImageFilter.GaussianBlur(6)).resize(size)
                rgb = Image.composite(rgb, Image.new("RGB", size, self.ink), reveal)
        im.paste(rgb, (x, y), mask)

    def draw(self, v):
        im = self.background(v)
        self._lights(im, v)
        self._object(im, v)
        for bounds, layer in self.sprites(v).values():
            place(im, layer, bounds)
        return im

    def frame(self, variant, shot, at, **options):
        return self.draw(self.layout(variant, shot, at, **options))

    def frames(self, variant, shot, **options):
        for at in range(self.doc["lengths"][SHOTS.index(shot)]):
            yield self.frame(variant, shot, at, **options)
