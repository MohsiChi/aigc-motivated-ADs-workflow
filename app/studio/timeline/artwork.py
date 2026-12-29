"""Bake text and normalized RGBA once. Existing revisions never need host fonts."""
from __future__ import annotations

import hashlib
import io
import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.core.word_rules import banned_terms

from ..models import Asset, StudioError, require
from ..project import sha
from .schema import Layer


def _mask(font, char):
    bitmap = font.getmask(char, mode="L")
    return bitmap.size, bytes(bitmap)


def font_for(text, size):
    if not text.strip() or any(ord(c) < 32 for c in text):
        raise StudioError("BAD_CAPTION", "字幕须为可见的单行文字")
    if hits := banned_terms(text):
        raise StudioError("V1_BLOCKER", "R6 字幕命中限制词", rule_id="R6", hits=hits)
    candidates = ([None] if text.isascii() else []) + [
        os.environ.get("STUDIO_FONT", ""), "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf", "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]
    for path in candidates:
        if path is not None and not Path(path).is_file():
            continue
        try:
            font = ImageFont.truetype(path, size) if path else ImageFont.load_default(size=size)
            missing = _mask(font, chr(0x10ffff))
            if all((m := _mask(font, c)) != missing and any(m[1]) for c in set(text) if not c.isspace()):
                return font, sha(Path(path)) if path else hashlib.sha256(font.font_bytes).hexdigest()
        except (ValueError, OSError):
            continue
    raise StudioError("FONT_UNAVAILABLE", "缺少能覆盖字幕的字体，请指定本机 STUDIO_FONT", exit_code=2)


def text_layout(layer):
    font, fingerprint = font_for(layer.text, layer.font_size)
    l, t, r, b = font.getbbox(layer.text)
    w, h = layer.width, layer.height
    if r-l > w-8 or b-t > h-6:
        raise StudioError("TEXT_CLIPPED", "字幕超出卡片，请缩短文案或调整素材清单", layer_id=layer.id,
                          text_size=[r-l, b-t], available=[w-8, h-6])
    return font, fingerprint, ((w-(r-l))//2-l, (h-(b-t))//2-t)


def make_card(layer):
    font, fingerprint, origin = text_layout(layer)
    image = Image.new("RGBA", (layer.width, layer.height), tuple(layer.paper))
    draw = ImageDraw.Draw(image)
    draw.text(origin, layer.text, font=font, fill=tuple(layer.ink))
    return image, fingerprint


def compile_layer(layer, files, repo=None, work=None):
    """With no repository return the predicted card and in-memory overlay for a proxy render."""
    if layer.kind == "caption":
        image, font = make_card(layer)
    else:
        font = None
        with Image.open(files[layer.asset]) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
        if layer.width and (layer.width, layer.height) != image.size:
            if layer.width*image.height != layer.height*image.width:
                raise StudioError("NON_UNIFORM_SCALE", "叠层须等比缩放", layer_id=layer.id)
            image = image.resize((layer.width, layer.height), Image.Resampling.LANCZOS)
        if not image.getbbox():
            raise StudioError("EMPTY_OVERLAY", "叠层完全透明", layer_id=layer.id)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    data = buffer.getvalue()
    origin = f"{layer.kind}:{layer.id}"
    if repo:
        output = work/"overlay.png"
        output.write_bytes(data)
        card = repo.put(output, "card", origin)
    else:
        card = Asset(kind="card", sha256=hashlib.sha256(data).hexdigest(), bytes=len(data), source=origin)
    params = layer.model_dump(exclude={"width", "height", "image", "font_sha256"})
    result = Layer(**params, width=image.width, height=image.height, image=card, font_sha256=font)
    return result, image


def load_layer(repo, layer):
    with Image.open(repo.path(layer.image.path)) as image:
        require(image.size == (layer.width, layer.height) and image.mode == "RGBA", "叠层规格不一致",
                layer=layer.id)
        return image.copy()


def place(image, transform):
    """Inverse similarity in pixel-corner coordinates, using premultiplied alpha at edges."""
    if transform is None:
        return image
    x, y, r, b = transform.bounds(image.size)
    c, s = math.cos(transform.angle)/transform.scale, math.sin(transform.angle)/transform.scale
    dx, dy = x-transform.x-.5, y-transform.y-.5
    affine = (c, s, image.width/2+c*dx+s*dy, -s, c, image.height/2-s*dx+c*dy)
    return image.convert("RGBa").transform((r-x, b-y), Image.Transform.AFFINE, affine,
                                           resample=Image.Resampling.BICUBIC).convert("RGBA")
