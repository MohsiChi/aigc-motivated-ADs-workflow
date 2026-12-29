"""Explicit edit authority and dependency closure are different sets."""
from __future__ import annotations

from ..models import Asset, MoveRequest, StudioError, digest, require
from ..planner import _conflicts, legal_y, nearest
from .artwork import compile_layer, text_layout
from .schema import AddOverlay, AnchorEdit, Layer, Restore, Sequence, SwayEdit, TextEdit, edit, parse
from .timing import COMPOSITOR, EFFECT, RELAY_RULE, RIG_RULE, node_key, preflight, segments

EARLY_RULES = [COMPOSITOR, EFFECT, RELAY_RULE, RIG_RULE, "integer-clearance/1"]
RULES = [*EARLY_RULES, "light-contrast/1", "target-points/1", "raw-scope/1"]


def references(seq, effect_id):
    return [dict(scene_id=s.id, layer_id=l.id, frames=[a+l.start, a+(l.end or s.length)], locked=s.locked)
            for s, a, _ in seq.timeline() for l in s.layers if l.effect == effect_id]


def _effect(seq, req):
    fx = next((e for e in seq.effects if e.id == req.effect_id), None)
    if not fx or not fx.editable:
        raise StudioError("EFFECT_LOCKED", "共享效果不存在或未开放编辑", effect=req.effect_id)
    if req.expected_px != fx.amplitude_px:
        raise StudioError("OLD_VALUE_MISMATCH", "效果幅度已变化", actual=fx.amplitude_px)
    refs = references(seq, req.effect_id)
    related = {r["scene_id"] for r in refs}
    allowed = set(req.authorized_scenes)
    if (not related or len(allowed) != len(req.authorized_scenes) or not allowed <= related or
            (req.scope == "shared" and allowed != related) or (req.scope == "local" and len(allowed) != 1)):
        raise StudioError("SHARED_SCOPE", "已列出所有引用，完整授权或选择单镜局部覆盖", references=refs,
                          authorized=sorted(allowed), required=sorted(related))
    if any(r["locked"] and r["scene_id"] in allowed for r in refs):
        raise StudioError("SCENE_LOCKED", "效果修改会影响锁定镜头", references=refs)
    original = fx.model_dump()
    if req.scope == "local" and len(related) > 1 and req.amplitude_px != fx.amplitude_px:
        fx = fx.model_copy(update={"id": "local_"+digest(req.model_dump())[:16]})
        if any(e.id == fx.id for e in seq.effects):
            raise StudioError("DUPLICATE_EFFECT", "局部效果 ID 已存在")
        seq.effects.append(fx)
        for s in seq.scenes:
            if s.id in allowed:
                for l in s.layers:
                    if l.effect == req.effect_id:
                        l.effect = fx.id
    fx.amplitude_px = req.amplitude_px
    return dict(editable_scope=dict(effect_id=req.effect_id, parameter="amplitude_px", scenes=sorted(allowed),
                                    scope=req.scope), references=refs, effect_before=original,
                effect_after=fx.model_dump(),
                dependency_group=digest(dict(effect=original, implementation=EFFECT)),
                check_scenes=sorted(related))


def _layer(seq, req, pinned_font):
    row = next((r for r in seq.timeline() if r[0].id == req.scene_id), None)
    if not row:
        raise StudioError("UNKNOWN_SCENE", "镜头不存在", scene_id=req.scene_id)
    s, start, _ = row
    if s.locked:
        raise StudioError("SCENE_LOCKED", "镜头已锁定", scene_id=s.id)
    layer = next((l for l in s.layers if l.id == req.layer_id), None)
    moving = isinstance(req, MoveRequest)
    if not layer or not (layer.editable_y if moving else layer.editable_text):
        raise StudioError("LAYER_LOCKED", "未授权的图层或字段", layer_id=req.layer_id)
    scope = dict(scene_id=s.id, layer_id=layer.id, parameter="y" if moving else "text")
    if not moving:
        if req.expected_text != layer.text:
            raise StudioError("OLD_VALUE_MISMATCH", "原字幕与预期不符", actual=layer.text)
        layer.text = req.text
        # Measure text without creating any files or rendering the timeline.
        layer.font_sha256 = pinned_font or text_layout(layer)[1]
        return dict(editable_scope=scope, old_text=req.expected_text, text=req.text,
                    font_sha256=layer.font_sha256)
    if req.expected_y != layer.y:
        raise StudioError("OLD_VALUE_MISMATCH", "原坐标与预期不符", actual_y=layer.y)
    if not s.safe[1] <= req.requested_y <= s.safe[3]-layer.height:
        raise StudioError("OUT_OF_BOUNDS", "请求超出安全画布", safe=s.safe)
    # Only protection spans which intersect the foreground's *visible* interval constrain it.
    visible = [(first+a, first+b) for p in segments(seq) for shot, first in p.inputs
               if shot.id == s.id for a, b in [p.visible(s)]]
    regions = []
    for r in s.protected:
        for a, b in visible:
            lo = max(a, r.start, layer.start)
            hi = min(b, r.end or s.length, layer.end or s.length)
            if lo < hi:
                regions.append(r.model_copy(update=dict(start=lo, end=hi)))
    constrained = s.model_copy(update=dict(protected=regions))
    intervals = legal_y(constrained, layer)
    y = nearest(intervals, req.requested_y, layer.y)
    reasons = list(_conflicts(constrained, start, layer, req, y))
    if reasons and req.resolution == "reject":
        raise StudioError("PROTECTED_OVERLAP", "请求侵入保护区", findings=reasons, nearest_safe=y)
    layer.y = y
    return dict(editable_scope=scope, old_y=req.expected_y, requested_y=req.requested_y, applied_y=y,
                findings=reasons, legal_y=intervals, candidate=dict(box=layer.bounds()))


def _anchor(seq, req):
    t = next((t for t in seq.transitions if t.id == req.transition_id), None)
    if not t or not t.editable:
        raise StudioError("RELAY_LOCKED", "接镜不允许编辑", transition=req.transition_id)
    anchor = getattr(t, req.side)
    if anchor.center != req.expected_center:
        raise StudioError("OLD_VALUE_MISMATCH", "接镜锚点与旧值不符", actual=anchor.center)
    anchor.center = req.center
    return dict(editable_scope=dict(transition=t.id, parameter=req.side+".center"),
                check_scenes=[t.left, t.right])


def _insert(seq, req, item, pinned_font):
    scene = next((s for s in seq.scenes if s.id == req.scene_id), None)
    if not scene or scene.locked or scene.id not in seq.origin.get("overlay_scenes", []):
        raise StudioError("OVERLAY_NOT_ALLOWED", "该镜头未授权新增图层", scene_id=req.scene_id)
    layer = req.layer
    if layer.id in {x.id for x in scene.layers+scene.protected}:
        raise StudioError("DUPLICATE_LAYER", "图层 ID 已存在", layer=layer.id)
    font = None
    if layer.kind == "caption":
        font = pinned_font or text_layout(layer)[1]
        w, h = layer.width, layer.height
    else:
        if not item or item.id != layer.asset or item.use != "render" or item.kind != "image":
            raise StudioError("ASSET_USE", "只能引用获准入镜的静态图片")
        if item.id not in {a.id for a in seq.assets}:
            seq.assets.append(item)
        w, h = item.info["width"], item.info["height"]
        if layer.width is not None:
            if w*layer.height != h*layer.width:
                raise StudioError("NON_UNIFORM_SCALE", "图片须等比缩放")
            w, h = layer.width, layer.height
    # No rasterization in plan. This in-memory identity is replaced with actual PNG bytes by apply.
    expected = dict(layer=layer.model_dump(), font=font, input=item.sha256 if item else None)
    token = Asset(kind="card", source="planned", sha256=digest(expected), bytes=1)
    args = layer.model_dump()
    args.update(width=w, height=h, image=token, font_sha256=font)
    scene.layers.append(parse(Layer, args))
    return dict(editable_scope=dict(scene_id=scene.id, layer_id=layer.id, parameter="insert"),
                source_asset=item.model_dump() if item else None, font_sha256=font)


def propose(base, request, versions, target=None, item=None, *, pinned_font=None, legacy_report=False):
    """Only archival verification supplies a sealed font digest. Live plans check the host font."""
    req = edit(request)
    parent = base.record
    old = parent.creative
    if req.base_revision != parent.revision:
        raise StudioError("STALE_PLAN", "计划基线已变化", head=parent.revision)
    seq = old.model_copy(deep=True)
    if isinstance(req, Restore):
        if (not target or req.target_revision != target.record.revision or
                target.record.creative.project_id != old.project_id):
            raise StudioError("INVALID_RESTORE", "不能恢复未提交的版本")
        seq = target.record.creative
        changes = dict(editable_scope=dict(restore=req.target_revision), restore_receipt=target.receipt_sha256)
    elif isinstance(req, AddOverlay):
        changes = _insert(seq, req, item, pinned_font)
    elif isinstance(req, SwayEdit):
        changes = _effect(seq, req)
    elif isinstance(req, AnchorEdit):
        changes = _anchor(seq, req)
    else:
        changes = _layer(seq, req, pinned_font)
    seq = parse(Sequence, seq)
    preflight(seq)
    parts = segments(seq)
    old_parts = {p.key: p for p in segments(old)}
    changed = [p for p in parts if node_key(old, old_parts[p.key], versions) != node_key(seq, p, versions)]
    if target:
        changed = [p for p in parts if parent.clips[p.key] != target.record.clips[p.key]]
    encode = [] if target else changed
    required = sum(p.length for p in encode)
    if required > old.budget.max_encode_frames:
        raise StudioError("BUDGET_EXCEEDED", "重编码范围超过预算", required=required, budget=old.budget.model_dump())
    cross = [p.key for p in changed if p.relay]
    checks = set(changes.get("check_scenes", []))
    checks.update(s.id for p in changed for s, _ in p.inputs)
    recompute = [p.key for p in encode]
    if changed:
        recompute += ["restore_copy" if target else "mux", "verify", "review"]
    plan = dict(schema_version=1, status="ready" if changed else "unchanged",
                project_id=seq.project_id, base_revision=parent.revision, base_receipt=base.receipt_sha256,
                request=req.model_dump(), creative_sha256=digest(old.model_dump()), findings=[],
                affected_frames=[[p.start, p.end] for p in changed],
                compute_scope=dict(encode=[p.key for p in encode], recompute=recompute,
                                   reuse=[p.key for p in parts if p not in encode],
                                   reused_from=target.record.revision if target else parent.revision,
                                   plates_reused=[s.id for s in seq.scenes], transitions=cross,
                                   check_scenes=sorted(checks), verify_delivery=[0, seq.total]),
                estimated_encoded_frames=required, budget=old.budget.model_dump(),
                external_cost_usd=0, rules=EARLY_RULES if legacy_report else RULES, tools=versions)
    plan.update(changes)
    plan["plan_id"] = digest(plan)
    return plan, seq


def bind_overlay(seq, plan, repo, work=None):
    """Text edits and new overlays create additional bitmaps. Proxies keep it in memory."""
    req = edit(plan["request"])
    overrides = {}
    if isinstance(req, (TextEdit, AddOverlay)):
        s = next(s for s in seq.scenes if s.id == req.scene_id)
        key = req.layer.id if isinstance(req, AddOverlay) else req.layer_id
        i = next(i for i, l in enumerate(s.layers) if l.id == key)
        files = {a.id: repo.path(a.path) for a in seq.assets if a.use == "render"}
        changed, image = compile_layer(s.layers[i], files, repo if work else None, work)
        require(changed.font_sha256 == plan["font_sha256"], "字体与已审计划不同", code="FONT_CHANGED")
        s.layers[i] = changed
        overrides[changed.image.sha256] = image
    return overrides


def repair_request(snap, frame, layer_id, *, requested_y=None, amplitude_px=None, scope="local"):
    seq = snap.record.creative
    if type(frame) is not int or not 0 <= frame < seq.total:
        raise StudioError("INVALID_RANGE", "反馈帧超出成片范围", exit_code=2)
    p = next(p for p in segments(seq) if p.start <= frame < p.end)
    s, actual = p.foreground(frame-p.start)
    l = next((l for l in s.layers if l.id == layer_id and l.start <= actual < (l.end or s.length)), None)
    if l is None:
        raise StudioError("HIDDEN_LAYER", "该帧没有此图层", frame=frame, scene=s.id)
    common = dict(schema_version=1, base_revision=snap.record.revision)
    if (requested_y is None) == (amplitude_px is None):
        raise StudioError("INVALID_REQUEST", "请指定字幕位置或共享效果幅度其中一项", exit_code=2)
    if requested_y is not None:
        return dict(**common, operation="move_layer_y", scene_id=s.id, layer_id=l.id,
                    expected_y=l.y, requested_y=requested_y, resolution="nearest_safe")
    if not l.effect:
        raise StudioError("NO_EFFECT", "该图层没有可调整的效果", layer=l.id)
    e = next(e for e in seq.effects if e.id == l.effect)
    refs = references(seq, e.id)
    return dict(**common, operation="set_effect", effect_id=e.id, expected_px=e.amplitude_px,
                amplitude_px=amplitude_px, scope=scope,
                authorized_scenes=sorted({r["scene_id"] for r in refs}) if scope == "shared" else [s.id])
