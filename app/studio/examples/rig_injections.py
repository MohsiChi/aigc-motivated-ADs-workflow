"""Labeled defects. This module only produces input frames and truth for scoring."""
from __future__ import annotations

import math

from PIL import Image, ImageOps

from .landmarks import glyph, registration


def test_object(holdout):
    image = glyph(2 if holdout else 0)
    marks = registration()
    if holdout:
        image = ImageOps.mirror(image)
        for key in ("anchors", "edge", "contour"):
            marks[key] = [[image.width-1-x, y] for x, y in marks[key]]
    return image, marks


def schedule(holdout):
    # Intentionally sparse. Continuous failures are scored as one event.
    if holdout:
        return [
            dict(kind="edge", frames=[9, 18], retained_alpha=.27),
            dict(kind="squeeze", frames=[30, 51], width_scale=.949),
            dict(kind="jitter", frames=[70, 71], delta=[-4, 5]),
            dict(kind="wave", frames=[86, 101], amplitude=5),
        ]
    return [
        dict(kind="wave", frames=[7, 19], amplitude=6),
        dict(kind="squeeze", frames=[31, 44], width_scale=.94),
        dict(kind="edge", frames=[54, 65], retained_alpha=.18),
        dict(kind="jitter", frames=[91, 92], delta=[6, -2]),
    ]


def damage(image, event, i, holdout):
    obj = ImageOps.mirror(image) if holdout else image.copy()
    dx = dy = 0
    if event["kind"] == "wave":
        source = obj.copy()
        for row in range(28, 229):
            shift = round(event["amplitude"]*math.sin(row/21+i*.28))
            # Bend a rail locally. The independent anchor rivets remain fixed.
            obj.paste((0,0,0,0), (0, row, 52, row+1))
            obj.paste(source.crop((0, row, 47, row+1)), (shift, row))
    elif event["kind"] == "squeeze":
        scaled_width = round(obj.width*event["width_scale"])
        narrow = obj.resize((scaled_width, obj.height), Image.Resampling.BICUBIC)
        obj = Image.new("RGBA", obj.size)
        obj.paste(narrow, ((obj.width-scaled_width)//2, 0))
    elif event["kind"] == "edge":
        alpha = obj.getchannel("A")
        edge = alpha.crop((0,0,22,alpha.height)).point(lambda v: round(v*event["retained_alpha"]))
        alpha.paste(edge, (0, 0))
        obj.putalpha(alpha)
    elif event["kind"] == "jitter":
        dx, dy = event["delta"]
    return (ImageOps.mirror(obj) if holdout else obj), dx, dy
