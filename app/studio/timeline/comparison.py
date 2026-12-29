"""Separate authorized raw pixel changes from ordinary inter-frame codec drift."""
from __future__ import annotations

from PIL import Image, ImageChops

from ..models import require
from .render import positioned, rgb_hash
from .rigid import intervals, percentile

MAX_OUTSIDE_MAE = 4.0
MAX_LARGE_ERROR_FRACTION = .01


def _allowed(plan, scene, layer):
    scope = plan["editable_scope"]
    if "effect_id" in scope:
        return (scene in scope["scenes"] and
                layer.effect in (scope["effect_id"], plan["effect_after"]["id"]))
    return scope.get("scene_id") == scene and scope.get("layer_id") == layer.id


class ChangeAudit:
    def __init__(self, repo, old, plan, *, legacy_report=False):
        self.legacy_report = legacy_report
        self.repo, self.old, self.plan = repo, old, plan
        self.images = {}
        self.effects = {e.id: e for e in old.creative.effects}
        self.scenes = {s.id: s for s in old.creative.scenes}
        self.rows = []

    def compare(self, part, frame, expected, before, actual):
        """The two compositions share one plate unless the request edits the handoff itself."""
        i, sid = frame.index, frame.scene_id
        prior = self.old.clips[part.key].input_rgb_sha256[i-part.start]
        if self.plan["request"]["operation"] == "move_anchor":
            require(part.relay and self.plan["editable_scope"]["transition"] == part.relay.id,
                    "接镜授权越界", code="LOCK_VIOLATION", frame=i)
            self.rows.append(dict(frame=i, input_changed=prior != rgb_hash(expected), scope="relay"))
            return
        original = positioned(self.repo, self.scenes[sid], frame.local, self.effects, self.images)
        old = frame.plate.copy()
        for item in original:
            old.paste(item.image.convert("RGB"), tuple(item.box), item.image.getchannel("A"))
        require(prior == rgb_hash(old), "无法重建父版编码输入", code="PARENT_RGB", frame=i)
        boxes = [x.box for x in (*original, *frame.placements) if _allowed(self.plan, sid, x.layer)]
        diff = ImageChops.difference(old, expected)
        changed = diff.getbbox() is not None
        if not self.legacy_report:
            red, green, blue = diff.split()
            any_channel = ImageChops.lighter(ImageChops.lighter(red, green), blue)
            changed_pixels = old.width*old.height - any_channel.histogram()[0]
        outside = Image.new("L", old.size, 255)
        for box in boxes:
            diff.paste((0, 0, 0), tuple(box))
            outside.paste(0, tuple(box))
        require(diff.getbbox() is None, "编码前 RGB 变化超出授权图层", code="RAW_SCOPE", frame=i, boxes=boxes)
        luma = (.2126, .7152, .0722, 0)
        delta = ImageChops.difference(before.convert("L", luma), actual.convert("L", luma))
        hist = delta.histogram(outside)
        samples = sum(hist)
        mae = sum(n*count for n, count in enumerate(hist))/max(1, samples)
        tail = sum(hist[25:])/max(1, samples)
        require(mae <= MAX_OUTSIDE_MAE and tail <= MAX_LARGE_ERROR_FRACTION,
                "重编码后授权区外的亮度漂移超过阈值", code="DECODED_SCOPE", frame=i, luma_mae=mae,
                over_24_fraction=tail)
        self.rows.append(dict(frame=i, scope="layers", input_changed=changed, allowed_boxes=boxes,
                              outside_raw_pixels_changed=0, outside_luma_samples=samples,
                              outside_luma_mae=round(mae, 6), outside_over_24_fraction=round(tail, 8)))
        if not self.legacy_report:
            self.rows[-1]["changed_raw_pixels"] = changed_pixels

    def report(self):
        maes = [(r["outside_luma_mae"], r["frame"]) for r in self.rows if r.get("outside_luma_samples")]
        maximum, worst = max(maes, default=(None, None))
        changed = [r["frame"] for r in self.rows if r["input_changed"]]
        # Resolve ties to the first frame so review links are deterministic.
        peak = max((r for r in self.rows if r.get("changed_raw_pixels")),
                   key=lambda r: r["changed_raw_pixels"], default=None)
        detail = dict(peak_change_frame=peak["frame"], peak_changed_pixels=peak["changed_raw_pixels"]) if peak else {}
        return dict(schema_version=1, operation=self.plan["request"]["operation"], **detail,
                    reencoded_frames=len(self.rows), changed_raw_frames=len(changed),
                    changed_raw_spans=intervals(changed), same_input_frames=len(self.rows)-len(changed),
                    raw_outside_changed_pixels=0 if maes else None, decoded_outside_inspected_frames=len(maes),
                    decoded_outside_luma_mae_max=maximum, worst_frame=worst,
                    decoded_outside_luma_mae_p95=percentile([m for m, _ in maes]),
                    decoded_outside_over_24_fraction_max=max((r["outside_over_24_fraction"] for r in self.rows
                                                             if "outside_over_24_fraction" in r), default=None),
                    thresholds=dict(max_luma_mae=MAX_OUTSIDE_MAE, max_over_24_fraction=MAX_LARGE_ERROR_FRACTION),
                    color_space="Pillow RGB24 decode to BT.709 Y, code values [0,255]")
