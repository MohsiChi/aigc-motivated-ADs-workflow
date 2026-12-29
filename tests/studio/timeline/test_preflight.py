"""Read-only staging, transform drift and published measurement coverage."""
import json

import pytest

from app.studio import Studio, StudioError
from app.studio.examples import rig_injections, rig_lab
from app.studio.project import read_json
from app.studio.timeline import ingest, rigid
from app.studio.timeline.schema import Manifest, Rig
from app.studio.timeline.timing import Pose


@pytest.mark.parametrize("problem,code", [
    ("crop", "OUT_OF_BOUNDS"), ("stretch", "NON_UNIFORM_SCALE"),
    ("protected", "PROTECTED_OVERLAP"), ("hidden", "HIDDEN_LAYER"), ("handoff", "RELAY_CLIPPED")
])
def test_scan_rejects_visual_conflicts_before_materialization(m2_manifest, problem, code):
    raw = json.loads(m2_manifest.read_text("utf8"))
    shot = raw["scenes"][0]
    if problem == "crop":
        shot["layers"][0]["x"] = 225
    if problem == "stretch":
        shot["layers"][0].update(width=22, height=24)
    if problem == "protected":
        shot["protected"] = [dict(id="logo", box=[70, 131, 155, 152])]
    if problem == "hidden":
        shot["layers"][1]["start"] = 9
    if problem == "handoff":
        raw["transitions"][0]["incoming"]["center"] = [1., 2.]
    manifest = Manifest.model_validate(raw)
    with pytest.raises(StudioError) as exc:
        ingest.scan(m2_manifest, None, manifest=manifest)
    assert exc.value.code == code
    assert manifest.scenes[0].safe is None  # scan did not modify the supplied schema


@pytest.mark.parametrize("rotation,scale", [(0.033, 1.0), (0.0, 1.038)])
def test_small_unplanned_similarity_preserves_shape_but_breaks_target(rotation, scale):
    base, description = rig_injections.test_object(False)
    intended = rig_lab.flight(27, False)
    displaced = Pose(intended.x, intended.y, intended.angle+rotation, intended.scale*scale)
    actual = rig_lab.place_on(rig_lab.ground(27, False), base, displaced)
    landmarks = Rig(**dict(description, reference="target", edge=[]))
    report = rigid.measure(actual, landmarks, intended, base.size)
    assert report["shape_px"] < 1 and report["motion_px"] < 1
    assert report["issues"] == ["RIG_TRANSFORM_DRIFT"]
    fitted = rigid.measure(actual, landmarks.model_copy(update={"reference": "fitted"}), intended, base.size)
    assert fitted["status"] == "passed" and fitted["motion_px"] is None


@pytest.mark.media
def test_review_uses_actual_maximum_and_boundaries(timeline, subtitle):
    studio = Studio.open(timeline)
    plan = studio.plan(subtitle)
    changed = studio.apply(subtitle, expect_plan=plan["plan_id"])
    revision = timeline/"revisions"/changed["revision"]
    result = studio.verify(changed["revision"])
    audit = result["authorization"]
    rows = read_json(revision/"scope.json")["frames"]
    peak = max(rows, key=lambda r: r["changed_raw_pixels"])
    assert audit["peak_change_frame"] == peak["frame"]
    assert audit["peak_changed_pixels"] == peak["changed_raw_pixels"] > 0
    all_stills = {s["frame"]: s for s in result["stills"]}
    assert "变化像素最多" in all_stills[peak["frame"]]["label"]
    assert all_stills[peak["frame"]]["scene_id"] == "A"
    assert "框外误差最高" in all_stills[audit["worst_frame"]]["label"]
    assert result["thresholds"]["relay"]["min_contrast"] == rigid.MIN_LIGHT_CONTRAST
    assert result["transitions"][0]["min_contrast"] >= rigid.MIN_LIGHT_CONTRAST
    assert "改动终点" in all_stills[audit["changed_raw_spans"][-1][1]-1]["label"]
