"""Portable offline evidence page. Only decoded frames and a labelled, unencoded mock-up."""
from __future__ import annotations

import html
import json
from pathlib import Path
from string import Template

from PIL import Image, ImageChops

from .checks import Evidence
from .models import Revision, require
from .project import sha


def make_review(stage: Path, evidence: Evidence, record: Revision, plan: dict):
    page = stage / "review"
    page.mkdir()
    project = record.creative
    start, end = plan["affected_frames"]
    frames = sorted({start, (start+end)//2, end-1})
    cuts = [i for i in (start, end) if 0 < i < project.total]
    spec = project.spec
    report = evidence.summary
    visual, comparison = report["visual"], report["comparison"]
    scene = next(s for s in project.scenes if s.id == plan["editable_scope"]["scene_id"])
    target = scene.layers[0]
    region = next((p for p in scene.protected if plan["findings"] and
                   p.id == plan["findings"][0]["protected"]), None)
    region = region or next(iter(scene.protected), None)
    if region:
        x0, y0, x1, y1 = region.box
    else:
        x0, y0, x1, y1 = target.bounds()
    # Shared crop in all three columns. The request is never written to a video.
    width = min(spec.width, max(x1-x0+100, int(spec.width * .58)))
    left = max(0, min(spec.width-width, (x0+x1-width)//2))
    height = min(spec.height, max(y1-y0+110, int(width*.56)))
    top = max(0, min(spec.height-height, (y0+y1-height)//2 + height//6))
    crop = (left, top, left+width, top+height)
    for i, variants in sorted(evidence.stills.items()):
        for name, image in variants.items():
            image.save(page / f"{i}-{name}.png", compress_level=3)
            if i in frames:
                image.crop(crop).save(page/f"{i}-{name}-zoom.png", compress_level=3)
    require(all({"before", "after", "request"} <= evidence.stills[f].keys() for f in frames),
            "缺少对照帧", code="MISSING_EVIDENCE")
    report["zoom_crop"] = list(crop)
    ids = {"before": "原版", "request": "冲突示意" if plan["findings"] else "请求示意", "after": "修订版"}
    delta = plan["old_y"]-plan["applied_y"]
    requested = plan["requested_y"]
    gap = max(x0-target.x-target.width, target.x-x1, y0-target.y-target.height, target.y-y1)
    overlap = plan["findings"][0]["observed"]["overlap_px2"] if plan["findings"] else 0
    reason = (f"请求位置与标识重叠 {overlap:,} px²。" if overlap else "请求位置进入标识的安全间距。")
    if not plan["findings"]:
        reason = "请求位置通过了保护区检查。"
    gap_text = f"与标识净距 {gap} px" if region else "画布范围内"
    positions = dict(before=plan["old_y"], request=requested, after=target.y)
    labels = dict(before=record.parent, request="仅供审片", after=record.revision)
    frames_html = ""
    for key in ids:
        frames_html += f"""
        <figure class="still {key}">
          <figcaption><b>{ids[key]}</b><span>{labels[key]}</span><strong>y {positions[key]}</strong></figcaption>
          <div class="image"><img data-frame="{key}" width="{spec.width}" height="{spec.height}"
             src="{frames[1]}-{key}.png" alt="{ids[key]}画面">
             <i class="box" aria-hidden="true"></i></div>
          <div class="zoom"><img data-frame="{key}-zoom" src="{frames[1]}-{key}-zoom.png"
             width="{width}" height="{height}" alt="{ids[key]}保护区放大"></div>
        </figure>"""
    buttons = "".join(f'<button data-index="{f}" aria-pressed="{str(f == frames[1]).lower()}">帧 {f}</button>'
                      for f in frames)
    cut_html = ""
    for i in cuts:
        cut_html += f'<article><div class="row"><h3>{i-1} → {i}</h3><button data-loop="{i}">循环切点 ↗</button></div>'
        for key in ("before", "after"):
            cut_html += f'<div class="pair"><div>{ids[key]}</div>'
            cut_html += "".join(f'<a href="{n}-{key}.png"><img loading="lazy" src="{n}-{key}.png" '
                                f'alt="{ids[key]} 帧 {n}"><span>{n}</span></a>' for n in (i-1, i))
            cut_html += "</div>"
        cut_html += "</article>"
    fps = spec.fps[0]/spec.fps[1]
    minimum = visual["min_mark_fraction"]
    marker = f'{minimum["value"]:.2%}' if minimum["value"] is not None else "未标注"
    worst = minimum["frame"] if minimum["frame"] is not None else start
    metadata = dict(fps=fps, frames=project.total, start=start, end=end, focus=frames[1])
    page_html = Template(Path(__file__).with_name("review.html").read_text(encoding="utf-8")).substitute(
        project=html.escape(project.title), scene=html.escape(scene.id), layer=html.escape(target.id),
        revision=record.revision, parent=record.parent, start=start, end=end, total=project.total,
        headline=f'字幕{"上移" if delta > 0 else "下移"} {abs(delta)} px', reason=reason, gap=gap_text,
        old=plan["old_y"], requested=requested, applied=target.y, focus=frames[1], buttons=buttons,
        proof=frames_html, cuts=cut_html, meta=json.dumps(metadata), frame_width=spec.width,
        frame_height=spec.height, fps=f"{fps:g}", seconds=f"{report['media']['duration_seconds']:g}",
        moved=comparison["changed_frames"], safe=comparison["unchanged_frames"],
        preserved=" · ".join(map(html.escape, comparison["unchanged_scenes"])), worst=worst,
        min_mark=marker, min_glyph=f'{visual["min_glyph_fraction"]["value"]:.2%}',
        peak=comparison["peak_frame"], tested=visual["frames_checked"],
        outside=comparison["outside_changed_pixels"], card_bottom=target.y+target.height,
        area=f"left:{x0/spec.width:.5%};top:{y0/spec.height:.5%};width:{(x1-x0)/spec.width:.5%};height:{(y1-y0)/spec.height:.5%}")
    (page/"index.html").write_text(page_html, encoding="utf-8")


def inspect_pictures(directory: Path, evidence: Evidence, crop: list[int]) -> list[dict]:
    """Check the actual PNGs, including their frame/variant mapping and every zoom crop."""
    pictures = []
    for index, variants in sorted(evidence.stills.items()):
        for role, frame in variants.items():
            images = [(role, frame)]
            if "request" in variants:
                images.append((role+"-zoom", frame.crop(tuple(crop))))
            for name, expected in images:
                relative = f"review/{index}-{name}.png"
                path = directory / relative
                require(path.is_file(), "缺少审片证据", code="MISSING_EVIDENCE", file=relative)
                with Image.open(path) as actual:
                    require(actual.mode == "RGB" and actual.size == expected.size and
                            ImageChops.difference(actual, expected).getbbox() is None,
                            "证据图与实帧不一致", code="EVIDENCE_MISMATCH", file=relative, frame=index)
                pictures.append(dict(frame=index, role=name, file=relative, sha256=sha(path)))
    return pictures
