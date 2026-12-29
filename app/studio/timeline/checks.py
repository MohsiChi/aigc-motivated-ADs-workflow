"""Recompute from delivery bytes, sealed sources, independent measurements and the approved edit."""
from __future__ import annotations

import math
from collections import defaultdict
from contextlib import closing, nullcontext

from PIL import Image, ImageChops, ImageStat

from ..models import StudioError, digest, require
from ..project import sha
from . import rigid
from .comparison import ChangeAudit
from .planning import propose, references
from .render import LIGHT_RGB, counters, layout_frames, rgb_hash
from .schema import AddOverlay, TextEdit, edit
from .timing import COMPOSITOR, EFFECT, RIG_RULE, center, node_key, preflight, segments

LIMITS = dict(max_card_mae=12., min_glyph_coverage=.76, min_ink_contrast=56.,
              max_luma_mae=6., max_layer_luma_mae=10., max_protected_luma_mae=9.)


def _scope(record, previous, plan, target, nodes, versions, legacy_report):
    seq = record.creative
    preflight(seq)
    if previous:
        req = edit(plan["request"])
        item = None
        if isinstance(req, AddOverlay):
            item = next((a for a in seq.assets if a.id == req.layer.asset), None)
        approved, predicted = propose(previous, req, plan["tools"], target, item,
                                      pinned_font=plan.get("font_sha256"), legacy_report=legacy_report)
        require(approved == plan and plan["status"] == "ready", "复算计划与执行授权不一致", code="RUN_SCOPE")
        if isinstance(req, (TextEdit, AddOverlay)):
            key = req.layer.id if isinstance(req, AddOverlay) else req.layer_id
            # Reuse the sealed bitmap on other hosts. Only the newly typeset card may differ.
            for a, b in zip(predicted.scenes, seq.scenes):
                if a.id == req.scene_id:
                    for old, new in zip(a.layers, b.layers):
                        if old.id == key:
                            require(new.image.sha256 != old.image.sha256, "新增或修改的图层缺少实际位图", code="CARD_UNCHANGED")
                            old.image = new.image
        require(predicted == seq, "授权外的创作改动", code="LOCK_VIOLATION")
    else:
        require(record.parent is None and plan is None, "缺少基线")
    parts = segments(seq)
    built = plan["compute_scope"]["encode"] if plan else [p.key for p in parts]
    actual = [n for n in nodes if n["action"] in ("encoded", "reused")]
    require([n["node"] for n in actual] == [p.key for p in parts], "执行节点不完整", code="RUN_SCOPE")
    for part, n in zip(parts, actual):
        clip = record.clips[part.key]
        require(n["key"] == clip.node_key and n["output"] == clip.file.path and n["frames"] == part.length,
                "片段执行记录不符", code="RUN_SCOPE", node=part.key)
        if part.key in built:
            require(n["action"] == "encoded" and clip.node_key == node_key(seq, part, versions),
                    "重编码节点摘要异常", code="RUN_SCOPE", node=part.key)
        else:
            source = (target or previous).record
            require(n["action"] == "reused" and n["source"] == source.revision and clip == source.clips[part.key],
                    "复用片段被替换", code="LOCK_VIOLATION", node=part.key)
    stats = counters(nodes)
    require(stats["encoded_frames"] == (plan["estimated_encoded_frames"] if plan else seq.total)
            and stats["encoded_frames"]+stats["reused_frames"] == seq.total
            and stats["plate_frames"] == (0 if plan else sum(s.length for s in seq.scenes))
            and stats["mux_calls"] == (0 if target else 1), "实际执行量不符", code="RUN_SCOPE")


def _delivery(repo, tools, record, folder):
    seq = record.creative
    parts = segments(seq)
    final = folder/"final.mp4"
    report = tools.probe(final, seq.spec, seq.total, starts=[p.start for p in parts])
    hashes = tools.frame_hashes(final, seq.total)
    report["segments"] = []
    for p in parts:
        file = record.clips[p.key].file
        path = repo.path(file.path)
        probe = tools.probe(path, seq.spec, p.length)
        decoded = tools.frame_hashes(path, p.length)
        require(hashes[p.start:p.end] == decoded, "成片与片段解码不一致", code="CLIP_MISMATCH", node=p.key)
        report["segments"].append(dict(node=p.key, frames=[p.start, p.end], sha256=file.sha256,
                                       distinct_frames=len(set(decoded)), checked=probe["timestamps_checked"]))
    return report, hashes


def _luma(image):
    return image.convert("L", (.2126, .7152, .0722, 0))


def _card(layer, placement, actual, detail):
    wanted = placement.image.convert("RGB")
    paper = Image.new("RGB", wanted.size, tuple(layer.paper))
    error = sum(ImageStat.Stat(ImageChops.difference(wanted, actual)).mean)/3
    delta = ImageChops.difference(_luma(wanted), _luma(paper))
    glyphs = delta.point([255 if n >= LIMITS["min_ink_contrast"] else 0 for n in range(256)])
    count = glyphs.histogram()[255]
    require(count > 4, "空白字幕或对比度不足", code="GLYPH_MISSING", **detail)
    match = ImageChops.difference(_luma(wanted), _luma(actual)).point(
        [255 if n <= 40 else 0 for n in range(256)])
    hit = ImageChops.darker(match, glyphs).histogram()[255]/count
    require(hit >= LIMITS["min_glyph_coverage"] and error <= LIMITS["max_card_mae"],
            "实际字幕与参考图不符", code="GLYPH_MISSING", glyph_fraction=hit, mae=error, **detail)
    return dict(glyph_fraction=round(hit, 6), card_mae=round(error, 5), glyph_pixels=count)


def _relay(p, i, actual):
    point = center(p.relay, i-p.start)
    observed = rigid.locate(actual, point, LIGHT_RGB, rigid.HANDOFF)
    err = math.dist(point, observed) if observed else None
    contrast = rigid.marker_contrast(actual, observed) if observed else None
    require(err is not None and err <= rigid.HANDOFF["position_px"] and contrast >= rigid.MIN_LIGHT_CONTRAST,
            "接镜高光消失、受遮挡或发生偏移", code="RELAY_JUMP", frame=i, node=p.key,
            target=point, observed=observed, contrast=contrast, min_contrast=rigid.MIN_LIGHT_CONTRAST)
    return dict(target=rigid.rounded(point), observed=rigid.rounded(observed), error_px=round(err, 4),
                contrast=contrast)


def _relay_summary(part, rows):
    t = part.relay
    values = [r["light"] for r in rows[part.start:part.end]]
    points = [v["observed"] for v in values]
    velocities = [[round(b[0]-a[0], 4), round(b[1]-a[1], 4)] for a, b in zip(points, points[1:])]
    speeds = [round(math.hypot(*v), 4) for v in velocities]
    max_error, worst = max((v["error_px"], part.start+i) for i, v in enumerate(values))
    jumps = [part.start+1+i for i, speed in enumerate(speeds) if speed > t.speed_limit]
    extra = {"min_contrast": min(v["contrast"] for v in values)} if "contrast" in values[0] else {}
    return dict(id=t.id, kind=t.kind, left=t.left, right=t.right, frames=[part.start, part.end], **extra,
                outgoing=t.outgoing.model_dump(), incoming=t.incoming.model_dump(), centers=points,
                velocity_px_per_frame=velocities, visible_frames=len(points), max_error_px=max_error,
                worst_frame=worst, max_speed=max(speeds), limit=t.speed_limit, speed_warnings=rigid.intervals(jumps))


def _pixels(seq, p, frame, actual, input_sha):
    detail = dict(frame=frame.index, scene_id=frame.scene_id, node=p.key)
    row = dict(**detail, local_frame=frame.local, layers=[], protected=[])
    if p.relay:
        row["light"] = _relay(p, frame.index, actual)
    # Separate reference composition, starting from a clean plate and the registered bitmaps.
    expected = frame.plate.copy()
    for item in frame.placements:
        expected.paste(item.image.convert("RGB"), tuple(item.box), item.image.getchannel("A"))
    delta = ImageChops.difference(_luma(expected), _luma(actual))
    for item in frame.placements:
        layer = item.layer
        info = dict(layer_id=layer.id, box=item.box, kind=layer.kind)
        if layer.kind == "caption":
            info.update(_card(layer, item, actual.crop(item.box), dict(**detail, target=layer.id)))
        if layer.rig:
            result = rigid.measure(actual, layer.rig, item.pose, (layer.width, layer.height),
                                   clean=frame.plate, expected=expected)
            if result["issues"]:
                raise StudioError(result["issues"][0], "刚性主体回归失败", exit_code=4, target=layer.id,
                                  measurements=result, **detail)
            info["rig"] = result
        err = ImageStat.Stat(delta.crop(item.box)).mean[0]
        require(err <= LIMITS["max_layer_luma_mae"], "叠层实图残差过大", code="LAYER_PIXELS", target=layer.id,
                mae=err, **detail)
        info["luma_mae"] = round(err, 5)
        row["layers"].append(info)
    scene = next(s for s in seq.scenes if s.id == frame.scene_id)
    for region in scene.protected:
        if region.start <= frame.local < (region.end or scene.length):
            err = ImageStat.Stat(delta.crop(region.box)).mean[0]
            require(err <= LIMITS["max_protected_luma_mae"], "保护区像素异常", code="PROTECTED_PIXELS",
                    target=region.id, mae=err, **detail)
            row["protected"].append(dict(id=region.id, luma_mae=round(err, 5)))
    err = ImageStat.Stat(delta).mean[0]
    require(err <= LIMITS["max_luma_mae"], "合成画面与成片不符", code="FRAME_PIXELS", mae=err, **detail)
    require(rgb_hash(expected) == input_sha, "编码前 RGB 与授权图层重建结果不同", code="RAW_FRAME_MISMATCH", **detail)
    row["luma_mae"] = round(err, 5)
    return row, expected


def _save_finding(exc, directory, record, part, frame, image):
    """Report a blocker against the unpublished run, never against the verified parent."""
    seq = record.creative
    layer = next((p.layer for p in frame.placements if p.layer.id == exc.details.get("target")), None)
    target = layer.id if layer else part.relay.id if part.relay else part.key
    node = f"effect:{layer.effect}" if layer and layer.effect else part.key
    related = references(seq, layer.effect) if layer and layer.effect else []
    params = (next(f.model_dump() for f in seq.effects if f.id == layer.effect) if related
              else part.describe())
    key = digest(dict(rule=exc.code, owner=node, renderer=COMPOSITOR, effect=EFFECT,
                      rule_version=RIG_RULE, params=params))
    evidence = directory.parent/f"fault-{frame.index}.png"
    image.save(evidence)
    exc.details["finding"] = dict(schema_version=1, rule_id=exc.code, stage="candidate",
        source="decoded_and_raw", status="blocked", revision=record.revision, parent=record.parent,
        scene_id=frame.scene_id, frames=[frame.index, frame.index+1], space="canvas_px", target=target,
        owner=node, severity="BLOCKER", group=key, review_references=related, automatic_changes=[],
        image=f"runs/{directory.parent.name}/{evidence.name}", image_sha256=sha(evidence))


def verify_assets(repo, tools, record, directory, *, previous, plan, target, nodes, versions,
                  build=False, legacy_report=False):
    _scope(record, previous, plan, target, nodes, versions, legacy_report)
    seq = record.creative
    report, hashes = _delivery(repo, tools, record, directory)
    timestamps = report.pop("pts")
    source = target or previous
    prior = tools.frame_hashes(source.directory/"final.mp4", seq.total) if source else None
    if target:
        require(sha(directory/"final.mp4") == sha(target.directory/"final.mp4"),
                "恢复版成片字节与指定历史版不符", code="RESTORE_MISMATCH")
    parts = segments(seq)
    reused = plan["compute_scope"]["reuse"] if plan else []
    count = differences = changed = 0
    rows, rigs = [], defaultdict(list)
    captions = defaultdict(list)
    audit = ChangeAudit(repo, previous.record, plan, legacy_report=legacy_report) if previous and not target else None
    parent_stream = closing(tools.rgb(previous.directory/"final.mp4", seq.spec)) if audit else nullcontext()
    with closing(tools.rgb(directory/"final.mp4", seq.spec)) as stream, parent_stream as old:
        for p in parts:
            hashes_in = record.clips[p.key].input_rgb_sha256
            with closing(layout_frames(repo, tools, seq, p)) as expected:
                for i, frame in enumerate(expected, p.start):
                    actual = next(stream, None)
                    require(actual is not None, "成片缺帧", frame=i, code="FRAME_COUNT")
                    if p.key in reused:
                        count += 1
                        differences += prior[i] != hashes[i]
                        require(prior[i] == hashes[i], "复用帧解码差异", code="LOCK_VIOLATION", frame=i)
                    elif prior:
                        changed += hashes[i] != prior[i]
                    try:
                        row, expected_rgb = _pixels(seq, p, frame, actual, hashes_in[i-p.start])
                        if legacy_report and "light" in row:
                            row["light"].pop("contrast")
                        if audit:
                            parent_rgb = next(old, None)
                            require(parent_rgb is not None, "父版解码缺帧", file="final.mp4", frame=i)
                            if p.key not in reused:
                                audit.compare(p, frame, expected_rgb, parent_rgb, actual)
                    except StudioError as exc:
                        if build:
                            _save_finding(exc, directory, record, p, frame, actual)
                        raise
                    for layer in row["layers"]:
                        key = f"{frame.scene_id}.{layer['layer_id']}"
                        if "rig" in layer:
                            rigs[key].append((i, layer["rig"]))
                        if "glyph_fraction" in layer:
                            captions[key].append((i, layer["glyph_fraction"]))
                    row.update(pts=timestamps[i], yuv_sha256=hashes[i], input_rgb_sha256=hashes_in[i-p.start],
                               reused=p.key in reused)
                    rows.append(row)
        require(next(stream, None) is None and len(rows) == seq.total, "成片帧数不符", code="FRAME_COUNT")
    if previous and not target:
        require(changed > 0, "已授权修改没有产生实际像素变化", code="NO_PIXEL_CHANGE")
    handoffs = [_relay_summary(p, rows) for p in parts if p.relay]
    findings = [{**f, "status": "resolved", "verified_in": record.revision} for f in (plan or {}).get("findings", [])]
    for entry in handoffs:
        for interval in entry["speed_warnings"]:
            findings.append(dict(rule_id="transition.speed", target=entry["id"], frames=interval,
                                 stage="decoded", severity="REVIEW", status="open", owner="motion",
                                 observed=entry["max_speed"], required=entry["limit"]))
    rig_report = {k: rigid.summary(v, seq.spec.fps) for k, v in rigs.items()}
    unknown = ["外来素材的主体身份、未标注区域的形状和文字语义需人审"]
    if seq.origin.get("v1_gate") == "unknown":
        unknown.append("V1 缺少完整的通过记录")
    for key, item in rig_report.items():
        if item["unknown"]:
            unknown.append(key+" 缺少适用的投影模型或有效边缘样本")
    # Preserve the serialization of early timeline/2 evidence. All versions
    # still run today's checks against the actual pixels above.
    relay_limits = dict(rigid.HANDOFF, min_contrast=rigid.MIN_LIGHT_CONTRAST)
    rig_limits = rigid.LANDMARKS.copy()
    if legacy_report:
        relay_limits.pop("min_contrast")
        rig_limits.pop("target_px")
    result = dict(schema_version=1, passed=True, status="verified", revision=record.revision,
                  parent=record.parent, project_id=seq.project_id, media=report,
                  comparison=dict(source_revision=source.record.revision if source else None,
                                  reused_frames=count, reused_differences=differences,
                                  changed_decoded_frames=changed, raw_frames_reconstructed=len(rows),
                                  max_luma_mae=max(row["luma_mae"] for row in rows)),
                  specification=seq.spec.model_dump(), transitions=handoffs, rigidity=rig_report,
                  captions={k:dict(frames_checked=len(v), visible=rigid.intervals(i for i, _ in v),
                                   min_glyph_coverage=min(x for _, x in v)) for k, v in captions.items()},
                  thresholds=dict(pixel=LIMITS, rigidity=rig_limits, relay=relay_limits),
                  findings=findings, manual_review=unknown, tools=versions, frame_digest=digest(rows))
    if audit:
        result["authorization"] = audit.report()
        if build:
            from ..project import write_json
            write_json(directory/"scope.json", dict(schema_version=1, frames=audit.rows))
        elif (directory/"scope.json").exists():
            from ..project import read_json
            require(read_json(directory/"scope.json") == dict(schema_version=1, frames=audit.rows),
                    "授权区域的逐帧检查与存档不同")
    return result, dict(schema_version=1, rows=rows)
