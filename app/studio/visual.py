"""Independent pixel tests for annotated, opaque overlays. No renderer imports."""
from __future__ import annotations

import hashlib

from PIL import Image, ImageChops, ImageStat

from .models import Layer, Scene, require


THRESHOLDS = {
    "reference_rgb_tolerance": 30, "decoded_rgb_tolerance": 62,
    "min_paper_fraction": .95, "min_glyph_fraction": .82, "min_mark_fraction": .78,
    "min_contrast": 80, "max_template_mae": 9, "max_old_luma_mae": 8,
    "max_edge_luma_mae": 18, "narrow_strip_px": 4,
    "edge_luma_tolerance": 26, "edge_search_radius": 4,
}


def _max_channel(image):
    r, g, b = image.split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b)


def _matches(image, color, tolerance):
    distances = _max_channel(ImageChops.difference(image, Image.new("RGB", image.size, tuple(color))))
    return distances.point([255 if n <= tolerance else 0 for n in range(256)])


def _fraction(sample, mask):
    total = mask.histogram()[255]
    require(total > 0, "参考图缺少目标颜色，需人工检查", code="VISUAL_UNKNOWN")
    return round(ImageChops.darker(sample, mask).histogram()[255]/total, 6)


def _mae(actual, expected, mask=None):
    stat = ImageStat.Stat(ImageChops.difference(actual, expected), mask)
    return round(sum(stat.mean)/3, 5)


def _edges(img, layer):
    # Locate top/bottom transitions from decoded pixels, without assuming the supplied y is correct.
    x0, y0, x1, y1 = layer.bounds()
    radius = THRESHOLDS["edge_search_radius"]
    paper = Image.new("RGB", (1, 1), tuple(layer.paper)).convert("L").getpixel((0, 0))
    def edge(y, step):
        candidates = range(y-step*radius, y+step*(radius+1), step)
        for row in candidates:
            if 0 <= row < img.height:
                line = img.crop((x0+layer.width//4, row, x1-layer.width//4, row+1)).convert("L")
                if abs(ImageStat.Stat(line).mean[0] - paper) <= THRESHOLDS["edge_luma_tolerance"]:
                    return row
        return None
    first, last = edge(y0, 1), edge(y1-1, -1)
    return [first, last+1 if last is not None else None]


def _image(repo, asset, size):
    with Image.open(repo.path(asset.path)) as source:
        require(source.mode == "RGB" and source.size == size, "参考图或字幕卡规格不符", file=asset.path)
        return source.copy()


def check_geometry(scene: Scene):
    """Recompute separation directly, independently of the planner's interval solver."""
    for layer in scene.layers:
        a, b, c, d = layer.bounds()
        x0, y0, x1, y1 = scene.safe
        require(x0 <= a < c <= x1 and y0 <= b < d <= y1, "图层越界",
                code="UNSAFE_LAYOUT", scene_id=scene.id, layer_id=layer.id)
        for region in scene.protected:
            l, t, r, bot = region.box
            gap = max(l-c, a-r, t-d, b-bot)
            require(gap >= region.clearance_px, "净距不足", code="UNSAFE_LAYOUT", scene_id=scene.id,
                    target=layer.id, protected=region.id, measured=gap, required=region.clearance_px)


class PixelCheck:
    def __init__(self, repo, scene):
        self.scene = scene
        layer = self.layer = scene.layers[0]
        self.card = _image(repo, layer.card, (layer.width, layer.height))
        tol = THRESHOLDS["reference_rgb_tolerance"]
        self.paper_mask = _matches(self.card, layer.paper, tol)
        self.glyph_mask = _matches(self.card.crop(layer.glyph_box), layer.ink, tol)
        self.regions = []
        for p in scene.protected:
            require(p.ink and p.reference, "缺少保护区视觉标注，需人工检查", code="VISUAL_UNKNOWN",
                    scene_id=scene.id, target=p.id)
            x0, y0, x1, y1 = p.box
            reference = _image(repo, p.reference, (x1-x0, y1-y0))
            self.regions.append((p, reference, _matches(reference, p.ink, tol)))

    def measure(self, frame, index, local_index, plate, old: Layer | None):
        thresholds = THRESHOLDS
        layer = self.layer
        actual = frame.crop(layer.bounds())
        glyph = actual.crop(layer.glyph_box)
        paper = _matches(actual, layer.paper, thresholds["decoded_rgb_tolerance"])
        ink = _matches(glyph, layer.ink, thresholds["decoded_rgb_tolerance"])
        paper_luma = ImageStat.Stat(actual.convert("L"), self.paper_mask).mean[0]
        ink_luma = ImageStat.Stat(glyph.convert("L"), self.glyph_mask).mean[0]
        measured = dict(edges=_edges(frame, layer), paper_fraction=_fraction(paper, self.paper_mask),
                        glyph_fraction=_fraction(ink, self.glyph_mask),
                        contrast=round(abs(paper_luma-ink_luma), 3), card_mae=_mae(actual, self.card),
                        marks=[], old_luma_mae=None)
        details = dict(scene_id=self.scene.id, frame=index, target=layer.id, measured=measured,
                       thresholds=thresholds)
        for p, expected, mask in self.regions:
            if p.start <= local_index < (p.end or self.scene.length):
                patch = frame.crop(p.box)
                fraction = _fraction(_matches(patch, p.ink, thresholds["decoded_rgb_tolerance"]), mask)
                error = _mae(patch, expected)
                measured["marks"].append(dict(id=p.id, fraction=fraction, mae=error))
                require(fraction >= thresholds["min_mark_fraction"] and error <= thresholds["max_template_mae"],
                        "成片保护图案缺失或受遮挡", code="MARK_OCCLUDED", protected=p.id, **details)
        require(measured["paper_fraction"] >= thresholds["min_paper_fraction"] and
                measured["edges"] == [layer.y, layer.y+layer.height],
                "成片字幕卡缺失或位置不符", code="CARD_POSITION", **details)
        require(measured["glyph_fraction"] >= thresholds["min_glyph_fraction"]
                and measured["contrast"] >= thresholds["min_contrast"]
                and measured["card_mae"] <= thresholds["max_template_mae"],
                "成片字形或对比度异常", code="GLYPH_MISSING", **details)
        if old and old.y != layer.y:
            # Only the part of the old card no longer covered by the new one should reveal the plate.
            mask = Image.new("L", (old.width, old.height), 255)
            dy = layer.y-old.y
            mask.paste(0, (0, dy, old.width, dy+old.height))
            # 4:2:0 blends chroma across a one-row reveal. Compare full-resolution BT.709
            # luma on that entire strip, even when the two card positions are 1 px apart.
            matrix = (.2126, .7152, .0722, 0)
            observed = frame.crop(old.bounds()).convert("L", matrix)
            clean = plate.crop(old.bounds()).convert("L", matrix)
            error = round(ImageStat.Stat(ImageChops.difference(observed, clean), mask).mean[0], 5)
            measured["old_luma_mae"] = error
            limit = (thresholds["max_edge_luma_mae"] if abs(dy) <= thresholds["narrow_strip_px"]
                     else thresholds["max_old_luma_mae"])
            measured["old_luma_limit"] = limit
            require(error <= limit, "旧位置仍有字幕残留",
                    code="OLD_CARD_REMAINS", **details)
        return measured

    def raw(self, plate, index, current_hash, old, old_hash):
        """Replay independently and bind the compared frames to bytes sent to each encoder."""
        def replay(layer, expected):
            image = plate.copy()
            image.paste(self.card, tuple(layer.bounds()))
            actual = hashlib.sha256(image.tobytes()).hexdigest()
            require(actual == expected, "实际编码输入与底片加指定图层的重建结果不符",
                    code="RAW_FRAME_MISMATCH", scene_id=self.scene.id, frame=index,
                    target=layer.id, expected=expected, actual=actual)
            return image

        current = replay(self.layer, current_hash)
        if not old:
            return {}
        before = replay(old, old_hash)
        delta = _max_channel(ImageChops.difference(current, before))
        count = delta.width*delta.height - delta.histogram()[0]
        delta.paste(0, tuple(old.bounds()))
        delta.paste(0, tuple(self.layer.bounds()))
        outside = delta.width*delta.height - delta.histogram()[0]
        require(count > 0 and outside == 0, "未编码差异越界或缺少变化", code="RAW_SCOPE",
                frame=index, changed=count, outside=outside)
        return dict(before_rgb_sha256=old_hash, after_rgb_sha256=current_hash,
                    inside_changed_pixels=count, outside_changed_pixels=outside)
