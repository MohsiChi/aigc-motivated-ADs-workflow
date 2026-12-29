"""Alternate scene order, IDs and dimensions guard against a demo-only solver."""
import random

import pytest

from app.studio.models import Asset, Budget, Layer, MoveRequest, Project, Protected, Scene, Spec, StudioError
from app.studio.planner import legal_y, nearest, node_keys, plan_edit, revised


def make_scene():
    plate = Asset(kind="plate", bytes=5, sha256="a" * 64, source="test")
    layer = Layer(id="title", x=30, y=70, width=40, height=10, editable_y=True, text="A",
                  glyph_box=[1, 1, 8, 8], ink=[10] * 3, paper=[240] * 3,
                  card=plate.model_copy(update={"kind": "card"}))
    return Scene(id="intro", length=22, safe=[5, 8, 95, 95], plate=plate, locked=False, layers=[layer],
                 protected=[Protected(id="badge", box=[45, 40, 90, 54], clearance_px=3)])


def setup_edit(**overrides):
    scene = make_scene()
    tail = Scene(id="first", length=7, safe=scene.safe, plate=scene.plate)
    project = Project(project_id="alternate", title="Test", font_source="self", font_sha256="e"*64,
                      spec=Spec(width=100, height=100, fps=[30, 1]), scenes=[scene, tail],
                      budget=Budget(max_encode_frames=22))
    request = dict(schema_version=1, scene_id="intro", layer_id="title", expected_y=70,
                   operation="move_layer_y", base_revision="r0003", requested_y=45, resolution="nearest_safe")
    return project, {**request, **overrides}


def plan(project, request, ffmpeg="test"):
    return plan_edit(project, "r0003", "a"*64, MoveRequest.parse(request),
                     {"ffmpeg": ffmpeg, "pillow": "test"})


def test_new_ids_and_order_are_data():
    p, req = setup_edit()
    edit = plan(p, req)
    assert edit["legal_y"] == [[8, 27], [57, 85]]
    assert edit["applied_y"] == 57 and edit["affected_frames"] == [0, 22]
    assert edit["findings"][0]["observed"]["overlap_px2"] == 25 * 9
    assert "encode:first" in edit["compute_scope"]["reuse"]
    assert edit["plan_id"] != plan(p, req, "new")["plan_id"]
    p.scenes.reverse()
    assert plan(p, req)["affected_frames"] == [7, 29]
    assert plan(p, req)["plan_id"] != edit["plan_id"]


def test_keys_do_not_invalidate_unrelated_clips():
    p, req = setup_edit()
    edit = plan(p, req)
    new = revised(p, edit)
    assert new.scenes[0].layers[0].y == 57 and p.scenes[0].layers[0].y == 70
    keys = lambda obj: [node_keys(s, obj, edit["tools"]) for s in obj.scenes]
    assert keys(new)[0] != keys(p)[0]
    assert keys(new)[1] == keys(p)[1]


@pytest.mark.parametrize("y", [8, 27, 57, 85])
def test_equality_at_canvas_and_clearance_is_safe(y):
    p, req = setup_edit(requested_y=y, resolution="reject")
    assert plan(p, req)["applied_y"] == y


def test_tie_breakers_noop_and_horizontal_distance():
    p, req = setup_edit(requested_y=42)
    assert plan(p, req)["applied_y"] == 57
    assert nearest([[0, 27], [57, 90]], 42, 20) == 27
    assert nearest([[0, 27], [57, 90]], 42, 42) == 27
    p.scenes[0].protected[0].box[0] = 73
    assert plan(p, req)["legal_y"] == [[8, 85]]
    edit = plan(p, dict(req, requested_y=70))
    assert edit["status"] == "unchanged" and edit["compute_scope"]["recompute"] == []


def test_intersection_over_time_can_be_empty():
    p, req = setup_edit()
    s = p.scenes[0]
    s.protected = [
        Protected(id="moving", box=[20, 5, 50, 45], clearance_px=2, end=9),
        Protected(id="moving", box=[20, 50, 50, 99], clearance_px=2, start=9),
    ]
    with pytest.raises(StudioError) as e:
        plan(p, req)
    assert e.value.code == "NO_SAFE_POSITION"


@pytest.mark.parametrize("changes,code", [
    ({"requested_y": -1}, "OUT_OF_BOUNDS"), ({"requested_y": 86}, "OUT_OF_BOUNDS"),
    ({"scene_id": "first"}, "SCENE_LOCKED"), ({"layer_id": "badge"}, "LAYER_LOCKED"),
    ({"scene_id": "missing"}, "UNKNOWN_SCENE"), ({"resolution": "reject"}, "PROTECTED_OVERLAP"),
    ({"expected_y": 72}, "OLD_VALUE_MISMATCH"), ({"base_revision": "r0001"}, "STALE_PLAN"),
    ({"x": 0}, "INVALID_REQUEST"), ({"requested_y": True}, "INVALID_REQUEST"),
    ({"requested_y": "20+1"}, "INVALID_REQUEST"), ({"expected_y": 70.0}, "INVALID_REQUEST"),
    ({"schema_version": True}, "INVALID_REQUEST"), ({"operation": "move_layer_x"}, "INVALID_REQUEST"),
    ({"schema_version": 2}, "INVALID_REQUEST"), ({"scene_id": "../x"}, "INVALID_REQUEST"),
])
def test_refusal(changes, code):
    with pytest.raises(StudioError) as e:
        plan(*setup_edit(**changes))
    assert e.value.code == code


def test_budget_and_layer_deny_by_default():
    p, req = setup_edit()
    p.budget.max_encode_frames = 21
    with pytest.raises(StudioError) as e:
        plan(p, req)
    assert e.value.code == "BUDGET_EXCEEDED"
    p.scenes[0].layers[0].editable_y = False
    with pytest.raises(StudioError) as e:
        plan(p, req)
    assert e.value.code == "LAYER_LOCKED"


def test_multiple_regions_agree_with_brute_force():
    rng = random.Random(471)
    scene = make_scene()
    layer = scene.layers[0]
    for _ in range(300):
        layer.height = rng.randint(1, 92)
        layer.x = rng.randint(0, 60)
        scene.protected = []
        for n in range(rng.randint(0, 8)):
            x, y = rng.randrange(85), rng.randrange(85)
            scene.protected.append(Protected(id=f"b{n}", box=[x, y, x+15, y+15],
                                             clearance_px=rng.randrange(10)))
        expected = []
        for y in range(8, 96 - layer.height):
            if not (5 <= layer.x <= 95 - layer.width):
                continue
            if all(max(p.box[0]-layer.x-layer.width, layer.x-p.box[2],
                       p.box[1]-y-layer.height, y-p.box[3]) >= p.clearance_px
                   for p in scene.protected):
                expected.append(y)
        assert [y for lo, hi in legal_y(scene, layer) for y in range(lo, hi+1)] == expected
