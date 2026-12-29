"""A drawn kinetic glyph. Straight rails, a circular handle and translucent edge probes."""
from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFont

ANCHORS = [(65, 64), (112, 64), (65, 192), (112, 192)]
RAIL = [(35, y) for y in (39, 74, 110, 146, 182, 217)]
CURVE = [(round(150+90*math.cos(math.radians(a))), round(128+90*math.sin(math.radians(a))))
         for a in range(-80, 81, 20)]
EDGE = [(16, y) for y in (54, 88, 126, 164, 198)]
RIVET = (252, 251, 231)
SIZE = (280, 256)


def registration(reference="target"):
    return dict(anchors=[list(p) for p in ANCHORS], contour=[list(p) for p in RAIL+CURVE],
                edge=[list(p) for p in EDGE], color=list(RIVET), reference=reference)


def glyph(variant=0):
    im = Image.new("RGBA", SIZE)
    d = ImageDraw.Draw(im)
    body, accent, shadow = [
        ("#16425c", "#58e6be", "#081e36"),
        ("#362f69", "#ff9778", "#171e41"),
        ("#1b455e", "#ffa437", "#0b2038")][variant]
    d.rounded_rectangle((11, 31, 26, 224), 7, fill=(160, 249, 232, 140))
    d.ellipse((44, 22, 256, 234), fill=body, outline=accent, width=3)
    d.ellipse((98, 76, 202, 180), fill=(0, 0, 0, 0), outline=shadow, width=7)
    d.arc((55, 33, 245, 223), -93, 94, fill=shadow, width=18)
    d.arc((82, 60, 218, 196), -90, 90, fill=accent, width=6)
    d.arc((89, 67, 211, 189), -90, 90, fill=accent, width=1)
    for angle in range(-87, 88, 4):
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        d.line([(150+71*c, 128+71*s), (150+76*c, 128+76*s)], fill=accent)
    d.rounded_rectangle((22, 22, 145, 234), radius=9, fill=body, outline=accent, width=3)
    d.rounded_rectangle((28, 29, 42, 226), radius=6, fill=shadow)
    d.rectangle((47, 30, 54, 226), fill=accent)
    d.rectangle((124, 30, 136, 226), fill=shadow)
    for y in range(36, 224, 6):
        d.line((128, y, 133, y-3), fill=accent)
    for y in (35, 217):
        d.rectangle((60, y, 118, y+5), fill=accent)
    d.rounded_rectangle((59, 87, 119, 168), radius=29, fill=shadow)
    d.ellipse((65, 93, 113, 141), outline=accent, width=2)
    d.polygon([(76, 130), (89, 99), (102, 130), (89, 123)], fill=accent)
    d.text((89, 152), "AX 04", font=ImageFont.load_default(size=13), fill=accent, anchor="mm")
    for x, y in ANCHORS+RAIL+CURVE:
        d.ellipse((x-7, y-7, x+7, y+7), fill=shadow)
        d.ellipse((x-4, y-4, x+4, y+4), fill=RIVET)
    return im
