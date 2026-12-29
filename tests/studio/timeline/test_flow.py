"""One caller, two kinds of material. No generated fixture lives in the repository."""

import pytest
from PIL import Image, ImageDraw

from app.studio import Studio
from app.studio.media import Media
from app.studio.models import Spec
from app.studio.project import sha, write_json


def make_source(tmp):
    tmp.mkdir()
    spec = Spec(width=320, height=240, fps=[25, 1])
    tools = Media.discover()

    def frames():
        for i in range(52):
            im = Image.new("RGB", spec.size, "#163048")
            ImageDraw.Draw(im).ellipse((70+i, 45, 104+i, 79), fill="#f35743")
            yield im

    tools.encode(tmp/"motion.mp4", frames(), spec)
    Image.new("RGB", spec.size, "#286851").save(tmp/"still.png")
    Image.new("RGBA", (32, 24), (227, 244, 209, 221)).save(tmp/"badge.png")
    data = {
        "schema_version": 1, "title": "Shift", "spec": spec.model_dump(),
        "assets": [
            {"id": "moving", "path": "motion.mp4", "use": "render"},
            {"id": "flat", "path": "still.png", "use": "render"},
            {"id": "badge", "path": "badge.png", "use": "render"},
        ],
        "scenes": [
            {"id": "intro", "source": "flat", "length": 50, "locked": True},
            {"id": "body", "source": "moving", "length": 51, "locked": False,
             "protected": [{"id": "seal", "box": [110, 90, 185, 120], "clearance_px": 8}],
             "layers": [
                 {"id": "brand", "kind": "image", "asset": "badge", "x": 15, "y": 20},
                 {"id": "caption", "kind": "caption", "text": "Phase 02", "x": 40, "y": 184,
                  "width": 240, "height": 36, "font_size": 22, "editable_y": True}]},
            {"id": "outro", "source": "flat", "length": 50, "locked": True},
        ],
        "transitions": [{"id": "handoff", "left": "intro", "right": "body", "overlap": 8,
                         "outgoing": {"center": [100, 40], "velocity": [5, 0]},
                         "incoming": {"center": [152, 40], "velocity": [5, 0]}}],
        "expected_frames": 143,
    }
    data["spec"]["transition"] = "relay"
    write_json(tmp/"manifest.json", data)
    return tmp/"manifest.json"


def move(head="r0001"):
    return dict(schema_version=1, base_revision=head, scene_id="body", layer_id="caption",
                operation="move_layer_y", expected_y=184, requested_y=100, resolution="nearest_safe")


@pytest.mark.media
def test_handoff_and_restore(tmp_path):
    source = make_source(tmp_path/"scratch")
    root = tmp_path/"另一个 工程"
    first = Studio.create(root, source)
    assert first["status"] == "verified"
    source.parent.rename(tmp_path/"offline")
    sdk = Studio.open(root)
    state = sdk.inspect()
    assert state["total_frames"] == 143 and state["head"] == "r0001"
    assert state["scenes"][1]["frames"] == [42, 93]
    tree = {p: sha(p) for p in root.rglob("*") if p.is_file()}
    plan = sdk.plan(move())
    assert plan == sdk.plan(move()) and plan["applied_y"] == 128
    assert plan["compute_scope"]["encode"] == ["relay:handoff", "body:body"]
    assert plan["estimated_encoded_frames"] == 51
    assert {p: sha(p) for p in root.rglob("*") if p.is_file()} == tree
    preview = sdk.render_range("r0001", 44, 55, request=move(), expect_plan=plan["plan_id"])
    assert preview["frames"] == [44, 55] and preview["proxy"] is True
    assert (root/preview["video"]).is_file() and sdk.inspect()["head"] == "r0001"
    revised = sdk.apply(move(), expect_plan=plan["plan_id"])
    assert revised["revision"] == "r0002" and revised["counts"]["encoded_frames"] == 51
    assert sdk.apply(move(), expect_plan=plan["plan_id"])["replayed"]
    report = Studio.open(root).verify("r0002")
    assert report["comparison"]["reused_frames"] == 92
    assert report["comparison"]["reused_differences"] == 0
    assert report["transitions"][0]["id"] == "handoff"
    assert (root/revised["review"]).exists()
    new = Studio.open(root)
    decision = dict(schema_version=1, revision="r0002", action="revise", author="test",
                    rule_id="editorial", frames=[60, 80], note="Keep the old caption")
    assert new.review(decision)["state"] == "changes_requested"
    assert sdk.inspect()["review"]["state"] == "changes_requested"
    restore = new.plan_restore("r0001")
    replay = new.restore("r0001", expect_plan=restore["plan_id"])
    assert replay["counts"]["encoded_frames"] == 0
    assert replay["parent"] == "r0002" and replay["revision"] == "r0003"
    assert sha(root/replay["video"]) == sha(root/first["video"])
    assert new.verify("r0003")["passed"]
    assert new.inspect()["review"]["state"] == "verified"
    assert new.restore("r0001", expect_plan=restore["plan_id"])["replayed"]
