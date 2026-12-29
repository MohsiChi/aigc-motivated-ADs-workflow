"""Pure layout planning. No filesystem, render or provider calls."""
from __future__ import annotations

from .models import Layer, MoveRequest, Project, Scene, StudioError, digest

RULES = "integer-clearance/1"
RENDERER = "rgb-paste/1"
ENCODER = "bt709-closed-gop/1"


def legal_y(scene: Scene, layer: Layer) -> list[list[int]]:
    """Intersect all frame constraints. Returned *integer* intervals include both endpoints."""
    left, top, right, bottom = scene.safe
    if layer.x < left or layer.x + layer.width > right or top + layer.height > bottom:
        return []
    intervals = [[top, bottom - layer.height]]
    for region in scene.protected:
        x0, y0, x1, y1 = region.box
        d = region.clearance_px
        if layer.x >= x1 + d or layer.x + layer.width <= x0 - d:
            continue
        # The two edges themselves are safe. Only remove the open interval between them.
        above, below = y0 - d - layer.height, y1 + d
        remaining = []
        for lo, hi in intervals:
            if lo <= above:
                remaining.append([lo, min(hi, above)])
            if hi >= below:
                remaining.append([max(lo, below), hi])
        intervals = remaining
    return intervals


def nearest(intervals, requested, old):
    if not intervals:
        raise StudioError("NO_SAFE_POSITION", "该图层在全部帧上没有共同合法位置", legal_y=[])
    candidates = [max(lo, min(hi, requested)) for lo, hi in intervals]
    return min(candidates, key=lambda y: (abs(y - requested), abs(y - old), y))


def _overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _conflicts(scene, start, layer, request, proposed):
    box = layer.bounds(request.requested_y)
    for p in scene.protected:
        x0, y0, x1, y1 = p.box
        d = p.clearance_px
        expanded = [x0 - d, y0 - d, x1 + d, y1 + d]
        if _overlap(box, expanded):
            yield dict(schema_version=1, rule_id="layout.protected_overlap", stage="plan",
                       source="geometry", revision=request.base_revision, scene_id=scene.id,
                       frames=[start + p.start, start + (p.end or scene.length)], space="canvas_px",
                       target=layer.id, protected=p.id, owner="layout", severity="BLOCKER",
                       observed=dict(requested_y=request.requested_y, overlap_px2=_overlap(box, p.box),
                                     requested_box=box, protected_box=p.box),
                       required=dict(clearance_px=d, exclusion_box=expanded),
                       proposal=dict(operation=request.operation, y=proposed), status="proposed")


def node_keys(scene: Scene, project: Project, tools: dict) -> dict:
    """Only the plate bytes, layers and stream parameters feed this scene."""
    inputs = dict(plate=scene.plate.sha256, length=scene.length, spec=project.spec.model_dump(),
                  layers=[layer.model_dump() for layer in scene.layers], font=project.font_sha256,
                  renderer=RENDERER, pillow=tools["pillow"])
    compose = digest(inputs)
    return {"compose": compose, "encode": digest(dict(compose=compose, encoder=ENCODER,
                                                     ffmpeg=tools["ffmpeg"], build=tools.get("ffmpeg_build")))}


def _scope(project, changed):
    recompute, reuse = [], []
    for s in project.scenes:
        reuse.append(f"plate:{s.id}")
        reuse.extend(f"card:{s.id}:{layer.id}" for layer in s.layers)
        nodes = [f"compose:{s.id}", f"encode:{s.id}"]
        (recompute if s.id == changed else reuse).extend(nodes)
    (recompute if changed else reuse).extend(["mux", "verify", "review"])
    return {"recompute": recompute, "reuse": reuse}


def plan_edit(project: Project, revision: str, receipt_sha256: str, request: MoveRequest,
              tools: dict) -> dict:
    if request.base_revision != revision:
        raise StudioError("STALE_PLAN", "请求基线已过期，请重新 inspect", head=revision)
    match = next((row for row in project.timeline() if row[0].id == request.scene_id), None)
    if not match:
        raise StudioError("UNKNOWN_SCENE", "镜头不存在", scene_id=request.scene_id)
    scene, start, end = match
    if scene.locked:
        raise StudioError("SCENE_LOCKED", "镜头已锁定", scene_id=scene.id)
    layer = next((item for item in scene.layers if item.id == request.layer_id), None)
    if layer is None or not layer.editable_y:
        raise StudioError("LAYER_LOCKED", "目标图层未授权修改纵坐标", layer_id=request.layer_id)
    if request.expected_y != layer.y:
        raise StudioError("OLD_VALUE_MISMATCH", "原坐标与预期不一致", actual_y=layer.y)
    intervals = legal_y(scene, layer)
    actual = nearest(intervals, request.requested_y, layer.y)
    if not (scene.safe[1] <= request.requested_y <= scene.safe[3] - layer.height):
        raise StudioError("OUT_OF_BOUNDS", "请求超出安全画布", safe=scene.safe, legal_y=intervals)
    findings = list(_conflicts(scene, start, layer, request, actual))
    if findings and request.resolution == "reject":
        raise StudioError("PROTECTED_OVERLAP", "请求位置侵入保护区，严格模式拒绝执行",
                          findings=findings, legal_y=intervals, nearest_safe=actual)
    changed = actual != layer.y
    encoded = scene.length if changed else 0
    if encoded > project.budget.max_encode_frames:
        raise StudioError("BUDGET_EXCEEDED", "超出本轮重编码上限", required=encoded,
                          budget=project.budget.model_dump())
    plan = dict(schema_version=1, status="ready" if changed else "unchanged",
                project_id=project.project_id, base_revision=revision, base_receipt=receipt_sha256,
                creative_sha256=digest(project.model_dump()), request=request.model_dump(),
                old_y=layer.y, requested_y=request.requested_y, applied_y=actual, legal_y=intervals,
                reason="nearest_safe" if findings else "requested_position_safe", findings=findings,
                candidate=dict(box=layer.bounds(actual), inside_safe=True, conflicts=[]),
                affected_frames=[start, end] if changed else [],
                editable_scope=dict(scene_id=scene.id, layer_id=layer.id, parameter="y"),
                compute_scope=_scope(project, scene.id if changed else None),
                estimated_encoded_frames=encoded, budget=project.budget.model_dump(),
                external_cost_usd=0, rules=RULES, renderer=RENDERER, encoder=ENCODER, tools=tools)
    return {**plan, "plan_id": digest(plan)}


def revised(project: Project, plan: dict) -> Project:
    result = project.model_copy(deep=True)
    scope = plan["editable_scope"]
    scene = next(s for s in result.scenes if s.id == scope["scene_id"])
    layer = next(item for item in scene.layers if item.id == scope["layer_id"])
    layer.y = plan["applied_y"]
    return Project.model_validate(result)
