"""Re-open actual assets and both deliveries. No historical pass flag participates."""
from __future__ import annotations

import hashlib
from contextlib import ExitStack, closing
from dataclasses import dataclass
from pathlib import Path

from .media import Media
from .models import MoveRequest, Revision, StudioError, digest, require
from .planner import plan_edit
from .project import Repository, Snapshot
from .visual import THRESHOLDS, PixelCheck, check_geometry


@dataclass
class Evidence:
    summary: dict
    frames: dict
    stills: dict


def _scope(record: Revision, previous: Snapshot | None, plan: dict | None):
    for scene in record.creative.scenes:
        check_geometry(scene)
    if not previous:
        require(not record.parent and not plan, "缺少父版本或计划")
        return None
    parent = previous.record
    require(record.parent == parent.revision and plan, "父版本或计划不一致")
    request = MoveRequest.parse(plan["request"])
    confirmed = plan_edit(parent.creative, parent.revision, previous.receipt_sha256, request, plan["tools"])
    require(plan == confirmed and plan["status"] == "ready", "计划与授权不一致")
    # Construct the only permitted diff directly, not via the render path's mutation helper.
    expected = parent.creative.model_dump()
    for scene in expected["scenes"]:
        if scene["id"] == request.scene_id:
            layer = next(l for l in scene["layers"] if l["id"] == request.layer_id)
            layer["y"] = plan["applied_y"]
        else:
            require(record.clips[scene["id"]] == parent.clips[scene["id"]],
                    "未授权的片段被替换", code="LOCK_VIOLATION", scene_id=scene["id"])
    require(record.creative.model_dump() == expected, "创作状态越权修改", code="LOCK_VIOLATION")
    return request.scene_id


def _delivery(media, repo, record, directory):
    project = record.creative
    final = directory / "final.mp4"
    report = media.probe(final, project.spec, project.total, starts=[a for _, a, _ in project.timeline()])
    hashes = media.frame_hashes(final, project.total)
    report["segments"] = []
    for scene, start, end in project.timeline():
        asset = record.clips[scene.id].file
        path = repo.path(asset.path)
        probe = media.probe(path, project.spec, scene.length)
        decoded = media.frame_hashes(path, scene.length)
        for i, (actual, segment) in enumerate(zip(hashes[start:end], decoded, strict=True)):
            require(actual == segment, "成片与片段解码不一致", code="CLIP_MISMATCH",
                    scene_id=scene.id, file=asset.path, frame=start+i)
        unique = len(set(decoded))
        require(scene.length == 1 or unique > 1, "镜头无动态变化", code="FROZEN_SCENE", scene_id=scene.id)
        report["segments"].append(dict(scene_id=scene.id, frames=[start, end], sha256=asset.sha256,
                                       distinct_decoded_frames=unique, decoded_frames=len(decoded),
                                       time_base=probe["time_base"], timestamps_checked=probe["timestamps_checked"]))
    return report, hashes


def _rgb(stack, media, path, spec):
    return stack.enter_context(closing(media.rgb(path, spec)))


def _next(stream, index, source):
    frame = next(stream, None)
    require(frame is not None, "RGB 解码缺帧", code="FRAME_COUNT", frame=index, file=source)
    return frame


def _summary(measures, scene):
    def stats(key, worst=max):
        index, value = worst(((i, v[key]) for i, v in measures.items() if v[key] is not None),
                             key=lambda pair: pair[1], default=(None, None))
        return {"value": value, "frame": index}
    marks = [(i, mark) for i, row in measures.items() for mark in row["marks"]]
    worst_frame, worst = min(marks, key=lambda p: p[1]["fraction"], default=(None, {}))
    layer = scene.layers[0]
    return dict(frames_checked=len(measures), method="decoded RGB24 / maximum channel distance",
                luma="Pillow L for contrast and edges, BT.709 for old-position residue", thresholds=THRESHOLDS,
                scene_id=scene.id, layer_id=layer.id, card_box=layer.bounds(), glyph_box_local=layer.glyph_box,
                paper_rgb=layer.paper, ink_rgb=layer.ink,
                protected=[dict(id=p.id, box=p.box, ink_rgb=p.ink, clearance_px=p.clearance_px)
                           for p in scene.protected],
                measured_edges=[list(y) for y in sorted({tuple(row["edges"]) for row in measures.values()})],
                min_paper_fraction=stats("paper_fraction", min), min_glyph_fraction=stats("glyph_fraction", min),
                min_contrast=stats("contrast", min), max_card_mae=stats("card_mae"),
                max_old_luma_mae=stats("old_luma_mae"),
                min_mark_fraction=dict(value=worst.get("fraction"), frame=worst_frame),
                max_mark_mae=max((m["mae"] for _, m in marks), default=None))


def verify_files(repo: Repository, media: Media, record: Revision, directory: Path, *,
                 previous: Snapshot | None, plan: dict | None, build=False, nodes=()) -> Evidence:
    """Stream evidence. Only an unpublished build may save a failure still."""
    changed = _scope(record, previous, plan)
    project = record.creative
    actual, hashes = _delivery(media, repo, record, directory)
    pts = actual.pop("pts")
    old_hashes = []
    parent_media = None
    if previous:
        parent_media, old_hashes = _delivery(media, repo, previous.record, previous.directory)
        require(pts == parent_media.pop("pts"), "新旧时戳不一致", code="BAD_TIMESTAMP")
    rows, stills, samples, visuals, changes = [], {}, set(), [], []
    unchanged = locked_differences = 0
    if changed:
        start, end = plan["affected_frames"]
        samples = {start-1, start, (start+end)//2, end-1, end}
    with ExitStack() as stack:
        final = _rgb(stack, media, directory/"final.mp4", project.spec)
        if previous:
            old_final = _rgb(stack, media, previous.directory/"final.mp4", project.spec)
        for scene, start, end in project.timeline():
            editing = scene.id == changed
            clip = record.clips[scene.id]
            measures = {}
            old = None
            checker = PixelCheck(repo, scene) if scene.layers else None
            if previous and checker:
                prior_scene = next(s for s in previous.record.creative.scenes if s.id == scene.id)
                prior = PixelCheck(repo, prior_scene)
                old = prior_scene.layers[0] if editing else None
            plate_inputs = []
            if checker or not previous:
                plates = _rgb(stack, media, repo.path(scene.plate.path), project.spec)
            for i in range(start, end):
                k = i-start
                frame = _next(final, i, "final.mp4")
                row = dict(frame=i, scene_id=scene.id, pts=pts[i], decoded_yuv420p_sha256=hashes[i])
                if previous:
                    before = _next(old_final, i, "parent/final.mp4")
                    row["parent_yuv420p_sha256"] = old_hashes[i]
                    different = hashes[i] != old_hashes[i]
                    if not editing:
                        unchanged += int(not different)
                        locked_differences += int(different)
                        require(not different, "锁定镜头出现解码变化", code="FRAME_SCOPE",
                                scene_id=scene.id, frame=i, changed=different)
                    if i in samples:
                        stills[i] = {"before": before, "after": frame}
                if checker or not previous:
                    plate = _next(plates, k, scene.plate.path)
                    if not previous:
                        plate_inputs.append(hashlib.sha256(plate.tobytes()).hexdigest())
                if checker:
                    try:
                        metrics = checker.measure(frame, i, k, plate, old)
                        measures[i] = row["visual"] = metrics
                        if previous:
                            row["parent_visual"] = prior.measure(before, i, k, plate, None)
                        old_hash = previous.record.clips[scene.id].input_rgb_sha256[k] if old else None
                        raw = checker.raw(plate, i, clip.input_rgb_sha256[k], old, old_hash)
                        if editing:
                            require(different, "目标帧没有解码变化", code="FRAME_SCOPE", scene_id=scene.id,
                                    target=checker.layer.id, frame=i, changed=different)
                            row["raw"] = raw
                            changes.append((i, raw))
                            if i in samples:
                                mock = plate.copy()
                                mock.paste(checker.card, (checker.layer.x, plan["requested_y"]))
                                stills[i]["request"] = mock
                    except StudioError:
                        if build:
                            frame.save(directory.parent / f"failure-{i}.png")
                        raise
                elif not previous:
                    require(plate_inputs[-1] == clip.input_rgb_sha256[k], "锁定底片与编码输入不一致",
                            code="RAW_FRAME_MISMATCH", scene_id=scene.id, frame=i)
                rows.append(row)
            if checker or not previous:
                require(next(plates, None) is None, "底片多帧", code="FRAME_COUNT", file=scene.plate.path)
            if not previous:
                source = next((n for n in nodes if n["node"] == f"plate:{scene.id}"), {})
                require(source.get("input_sha256") == digest(plate_inputs),
                        "无损底片与原始输入不一致", file=scene.plate.path)
            if checker:
                visuals.append(_summary(measures, scene))
        require(next(final, None) is None and (not previous or next(old_final, None) is None),
                "RGB 解码多帧", code="FRAME_COUNT")
    require(visuals, "缺少可验证的视觉标注", code="VISUAL_UNKNOWN")
    comparison = None
    if previous:
        require(changes, "没有目标画面差异")
        peak, maximum = max(changes, key=lambda pair: pair[1]["inside_changed_pixels"])
        comparison = dict(unchanged_frames=unchanged, locked_differences=locked_differences, changed_frames=len(changes),
                          unchanged_scenes=[s.id for s in project.scenes if s.id != changed],
                          outside_changed_pixels=sum(r["outside_changed_pixels"] for _, r in changes),
                          min_inside_changed_pixels=min(r["inside_changed_pixels"] for _, r in changes),
                          max_inside_changed_pixels=maximum["inside_changed_pixels"], peak_frame=peak,
                          affected_frames=plan["affected_frames"], editable_scope=plan["editable_scope"],
                          segment_matches=len(hashes), parent_segment_matches=len(old_hashes))
    frames = dict(schema_version=1, revision=record.revision, parent=record.parent, frames=rows)
    summary = dict(schema_version=1, passed=True, status="verified", revision=record.revision,
                   parent=record.parent, media=actual, parent_media=parent_media,
                   visual=next((v for v in visuals if v["scene_id"] == changed), visuals[0]),
                   comparison=comparison, tools=media.versions, frames_sha256=digest(frames),
                   verified_checks=["creative_scope", "geometry", "clip_decode", "timestamps",
                                    "raw_rgb", "decoded_pixels", "stream_spec"],
                   human_review=["构图与审美", "商品声明与最终采用"])
    return Evidence(summary, frames, stills)
