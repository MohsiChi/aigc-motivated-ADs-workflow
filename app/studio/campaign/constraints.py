"""Pure spatial gates, separate from decoded evidence and from the experimental truth."""
from __future__ import annotations

from itertools import combinations

from PIL import Image

from ..models import StudioError
from .drawing import Artwork, SHOTS, VARIANTS
from .schema import Manifest, Settings


def within(bounds, area, margin=0):
    x, y, r, b = bounds
    return (area[0]+margin <= x < r <= area[2]-margin
            and area[1]+margin <= y < b <= area[3]-margin)


def intersects(a, b, gap=0):
    return (a[0] < b[2]+gap and b[0] < a[2]+gap
            and a[1] < b[3]+gap and b[1] < a[3]+gap)


class TracedArtwork(Artwork):
    """Keep one unlabelled frame only during encoding, never a second render."""
    recording = False
    underlay = None

    def _object(self, im, v):
        super()._object(im, v)
        if self.recording:
            self.underlay = im.copy()


def artwork(doc: Manifest, paths):
    try:
        with Image.open(paths[doc.facts.photo]) as image:
            w, h = image.size
            allowed = (0, 0, w, h)
            points = [doc.facts.focus, *doc.facts.outline]
            if (image.format not in ("PNG", "JPEG") or w*h > 32_000_000 or
                    any(x >= w or y >= h for x, y in points)
                    or not within(doc.facts.landmark, allowed)):
                raise StudioError("BAD_PHOTO", "商品原图、轮廓或标识坐标无效")
        with Image.open(paths[doc.brand.logo]) as logo:
            if (logo.format != "PNG" or logo.width*logo.height > 8_000_000
                    or logo.width*52 != logo.height*192
                    or logo.convert("RGBA").getchannel("A").getbbox() is None):
                raise StudioError("BAD_LOGO", "标识须为可见的 192:52 等比例 PNG")
        art = TracedArtwork(doc.model_dump(), paths)
        if not within(doc.facts.landmark, art.origin) or art.photo.height > art.photo.width*2:
            raise StudioError("BAD_PHOTO", "标识必须位于商品轮廓内，需调整裁切与宽高比")
        # A declared mark outside the silhouette must never silently measure the background.
        l, t, r, b = doc.facts.landmark
        roi = art.alpha.crop((l-art.origin[0], t-art.origin[1], r-art.origin[0], b-art.origin[1]))
        if roi.getextrema()[0] < 160:
            raise StudioError("BAD_PHOTO", "商品标识与轮廓冲突")
        for face in ("latin", "copy"):
            art.text("Studio", 30, art.paper, kind=face)
        return art
    except (OSError, Image.DecompressionBombError, ValueError, TypeError) as exc:
        raise StudioError("INVALID_ASSET", "无法读取商品图片、标识或字体", reason=str(exc)) from exc


def visible(v):
    """The silhouette and the macro insert intentionally do not display the entire board."""
    return not (v.style == "A" and v.progress < .57 or v.style == "B" and v.progress < .76)


def conflict(boxes, v, doc, settings, *, cover=False):
    region = v.crop if cover else (0, 0, *v.size)
    margin, clearance = doc.brand.safe_px, doc.brand.clearance_px

    def hit(code, *objects):
        return dict(code=code, variant=v.variant, shot=v.shot, frame_in_shot=v.at, cover=cover,
                    objects=list(objects), boxes={k: boxes[k] for k in objects if k in boxes},
                    region=region, clearance=clearance)

    if cover and not visible(v):
        return hit("INCOMPLETE_PRODUCT", "product", "mark")
    content = {k: bounds for k, bounds in boxes.items() if k != "mark"}
    if v.style == "B" and not visible(v):
        # Text must still clear the intentional macro aperture.
        content["product"] = (18, v.crop[1]+246, v.size[0]-18, v.crop[3]-213)
    for key, bounds in content.items():
        if key == "product" and v.style == "B" and not visible(v):
            continue
        if not within(bounds, region, margin):
            return hit("SAFE_AREA", key)
    for a, b in combinations(content, 2):
        gap = clearance if {"product", "logo"} & {a, b} else 3
        if intersects(content[a], content[b], gap):
            return hit("COLLISION", a, b)
    if v.shot == "offer" and v.square and settings.square_exclusion:
        for key, bounds in content.items():
            if intersects(bounds, settings.square_exclusion, clearance):
                return hit("PLATFORM_OVERLAP", key, "platform")
    return None


def cover_layout(doc, art, settings, variant):
    frame = settings.covers[variant]
    shot, at = doc.locate(frame)
    v = art.layout(variant, shot, at, **settings.options(variant, shot))
    boxes = art.boxes(v)
    failure = conflict(boxes, v, doc, settings, cover=True)
    if failure:
        raise StudioError("COVER_REJECTED", "封面将裁掉、遮挡或隐藏必保对象，请换帧或重排", finding=failure)
    return dict(frame=frame, shot=shot, frame_in_shot=at, crop=list(v.crop),
                protected={k: list(b) for k, b in boxes.items()}, margin=doc.brand.safe_px)


def preflight(doc: Manifest, art: Artwork, settings: Settings):
    doc.facts.price(settings.price_id)
    covers, checked, unique = {}, 0, set()
    for variant in VARIANTS:
        for shot, length in zip(SHOTS, doc.lengths):
            args = settings.options(variant, shot)
            signature = (variant if shot == "open" else variant[-1], shot, tuple(args.items()))
            if signature in unique:
                continue
            unique.add(signature)
            for at in range(length):
                v = art.layout(variant, shot, at, **args)
                failure = conflict(art.boxes(v), v, doc, settings)
                if failure:
                    raise StudioError("LAYOUT_REJECTED", "画面或标识未通过安全区检查", finding=failure)
                checked += 1
        covers[variant] = cover_layout(doc, art, settings, variant)
    return dict(unique_frames_checked=checked, references_checked=len(VARIANTS)*doc.total,
                covers=covers)
