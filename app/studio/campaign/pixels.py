"""Checks on decoded RGB regions. No model or network is needed to run this layer."""
from __future__ import annotations

from contextlib import closing

from PIL import Image, ImageChops, ImageStat

from ..models import require
from .constraints import visible
from .drawing import Layout
from .schema import spec

# Frozen before evaluating the held-out clips. Scores refer to the known
# artwork, not to arbitrary objects detected in unrelated footage.
GLYPH_LIMIT = 18.0
MARK_LIMIT = 13.0
PRICE_LIMIT = .12
REGISTRATION_LIMIT = 9.0


def mae(a, b, mask=None):
    distance = ImageChops.difference(a.convert("L"), b.convert("L"))
    return round(ImageStat.Stat(distance, mask=mask).mean[0], 4)


def mark_reference(art, v):
    bounds = art.landmark(v)
    x, y, r, b = art.product_bounds(v)
    size = bounds[2]-bounds[0], bounds[3]-bounds[1]
    # Project the exact *pixel edges* of the decoded window back into source
    # space. Independently rounding the source patch causes a false half-pixel shift.
    sx, sy = art.photo.width/(r-x), art.photo.height/(b-y)
    roi = ((bounds[0]-x)*sx, (bounds[1]-y)*sy, (bounds[2]-x)*sx, (bounds[3]-y)*sy)
    return art.photo.resize(size, Image.Resampling.BICUBIC, box=roi)


def mark_error(art, v, image):
    """Compare the projected source with decoded pixels at the prescribed location."""
    ref = mark_reference(art, v)
    x, y, r, b = art.landmark(v)
    if ref.width < 5 or ref.height < 5:
        return None
    expected = ref.crop((1, 1, ref.width-1, ref.height-1)).convert("L")
    return mae(image.crop((x+1, y+1, r-1, b-1)), expected)


def opaque_error(image, sprite):
    bounds, layer = sprite
    mask = layer.getchannel("A").point([0]*230+[255]*26)
    if mask.getbbox() is None:
        return None
    return mae(image.crop(bounds), layer, mask)


def price_error(image, sprite):
    """Disagreement over the UNION of printed and expected ink, including missing strokes."""
    bounds, glyph = sprite
    expected = glyph.getchannel("A").point([0]*125+[255]*131)
    actual = image.crop(bounds).convert("L").point([255]*128+[0]*128)
    diff = ImageChops.difference(expected, actual)
    union = ImageChops.lighter(expected, actual)
    return round(ImageStat.Stat(diff).sum[0]/max(1, ImageStat.Stat(union).sum[0]), 5)


def price_scores(art, v, image):
    scores = {}
    for key, p in art.prices.items():
        if not p["approved"]:
            continue
        frame = Layout(v.variant, v.shot, v.at, v.length, v.offset, key, v.dock)
        scores[key] = price_error(image, art.sprites(frame)["amount"])
    return scores


def inspect_rgb(media, file, art, variant, shot, options, *, enforce=True):
    """Inspect every display frame. Bind these measurements to all muxes via YUV hashes."""
    length = art.doc["lengths"][("open", "detail", "offer").index(shot)]
    v = art.layout(variant, shot, 0, **options)
    worst, counts, residue = {}, {}, {}
    max_errors = {}
    anomalies = []

    def observe(name, value, limit):
        counts[name] = counts.get(name, 0)+1
        if value is None or value > limit:
            anomalies.append(dict(layer=name, at=index, error=value, limit=limit))
        if name not in worst or (value is not None and value > max_errors[name]):
            worst[name], max_errors[name] = index, value if value is not None else -1

    frames = 0
    with closing(media.rgb(file, spec(variant))) as stream:
        for index, image in enumerate(stream):
            frames += 1
            v = art.layout(variant, shot, index, **options)
            for name, sprite in art.sprites(v).items():
                observe(name, opaque_error(image, sprite), GLYPH_LIMIT)
            if visible(v):
                observe("product_mark", mark_error(art, v, image), MARK_LIMIT)
            if shot == "offer":
                scores = price_scores(art, v, image)
                observe("price_ink", scores[v.price], PRICE_LIMIT)
                for key, error in scores.items():
                    if key == v.price or art.prices[key]["amount"] == art.prices[v.price]["amount"]:
                        continue
                    residue[key] = residue.get(key, 0)+int(error <= PRICE_LIMIT)
                    if error <= PRICE_LIMIT:
                        anomalies.append(dict(layer="superseded_price", at=index, edition=key))
    require(frames == length, "解码像素检查缺帧", code="FRAME_COUNT")
    if enforce:
        require(not anomalies, "解码画面与商品、品牌或价格不符", code="PIXEL_MISMATCH",
                variant=variant, shot=shot, findings=anomalies[:12], count=len(anomalies))
    return dict(frames=frames, measurements=counts, worst_frames=worst, peak_errors=max_errors,
                alternatives_visible=residue, findings=anomalies)
