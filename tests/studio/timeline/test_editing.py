"""Cross-shot and feedback authorization tests. Every module uses real sealed media."""

import pytest

from app.studio import Studio, StudioError
from app.studio.project import sha

pytestmark = pytest.mark.media


def snap(root):
    return {p.relative_to(root): sha(p) for p in root.rglob("*") if p.is_file()}


def decision(**overrides):
    template = dict(schema_version=1, revision="r0001", rule_id="editorial", author="fixture",
                    action="accept", frames=[0,26], note="All clear")
    return {**template, **overrides}


def test_permissions_from_one_frame_and_local_clone(timeline):
    api = Studio.open(timeline)
    before = snap(timeline)
    local = api.propose_repair(3, "ball", amplitude_px=4)
    shared = api.propose_repair(3, "ball", amplitude_px=4, scope="shared")
    assert local["references"] == shared["references"]
    assert local["dependency_group"] == shared["dependency_group"]
    assert local["effect_after"]["id"] != "float"
    assert shared["compute_scope"]["encode"] == ["body:A","relay:light","body:B"]
    assert local["compute_scope"]["encode"] == ["body:A","relay:light"]
    assert local["compute_scope"]["check_scenes"] == ["A","B"]
    with pytest.raises(StudioError) as exc:
        api.plan(dict(shared["request"], authorized_scenes=["A"]))
    assert exc.value.code == "SHARED_SCOPE"
    with pytest.raises(StudioError) as exc:
        api.propose_repair(8,"ball",amplitude_px=12)
    assert exc.value.code=="HIDDEN_LAYER"
    assert snap(timeline)==before
    done = api.apply(local["request"], expect_plan=local["plan_id"])
    assert done["counts"]["encoded_frames"] == 11
    state = api.inspect()
    assert state["scenes"][0]["layers"][0]["effect"].startswith("local_")
    assert state["scenes"][1]["layers"][0]["effect"]=="float"
    assert api.verify("r0002")["authorization"]["raw_outside_changed_pixels"]==0
    with pytest.raises(StudioError) as exc:
        api.apply(shared["request"], expect_plan=shared["plan_id"])
    assert exc.value.code=="STALE_PLAN"


def test_human_decisions_scope_expiry_and_review(timeline, subtitle):
    api = Studio.open(timeline)
    stamp = api.review()
    assert stamp["unresolved"] and stamp["state"]=="verified"
    assert api.review(decision())["state"]=="verified"
    warning = stamp["unresolved"][0]
    waiving = decision(**warning, expected_input=stamp["input_sha256"], action="waive")
    for key, value in (("rule_id","R6"), ("rule_id","FRAME_COUNT"), ("rule_id","RIG_DEFORMED"),
                       ("target","other"), ("frames",[1, 2]), ("expected_input",None)):
        with pytest.raises(StudioError) as exc:
            api.review({**waiving, key:value})
        assert exc.value.code=="NON_WAIVABLE"
    assert api.review(waiving)["state"]=="approved"
    assert api.review(decision(frames=[0,1], action="revise"))["state"]=="changes_requested"
    assert api.review(decision(frames=[0,1]))["state"]=="approved"
    updated = api.apply(subtitle,expect_plan=api.plan(subtitle)["plan_id"])
    assert updated["revision"]=="r0002"
    current = Studio.open(timeline).review()
    assert current["state"]=="verified" and current["inactive_events"]==4
    assert current["input_sha256"]!=stamp["input_sha256"] and current["unresolved"]
    assert api.review(revision="r0001")["state"]=="approved"
    with pytest.raises(StudioError) as exc:
        api.review({**waiving,"revision":"r0002"})
    assert exc.value.code=="STALE_REVIEW"
    path = timeline/"decisions.json"
    path.write_text(path.read_text("utf8").replace("All clear","tampered"),encoding="utf8")
    with pytest.raises(StudioError) as exc:
        api.review()
    assert exc.value.code=="INTEGRITY_ERROR"


def test_text_changes_are_independent_r6_and_replay(timeline, monkeypatch):
    sdk = Studio.open(timeline)
    req = dict(schema_version=1, base_revision="r0001", operation="replace_text", scene_id="A",
               layer_id="sub", expected_text="A line", text="Orbit 9")
    for text, code in [("全网首发","V1_BLOCKER"), ("x"*100,"TEXT_CLIPPED"), ("    ","BAD_CAPTION")]:
        with pytest.raises(StudioError) as err:
            sdk.plan(dict(req, text=text))
        assert err.value.code==code
    plan = sdk.plan(req)
    preview = sdk.render_range("r0001", 0, 6, request=req, expect_plan=plan["plan_id"])
    assert (timeline/preview["video"]).is_file()
    change = sdk.apply(req, expect_plan=plan["plan_id"])
    assert change["counts"]["encoded_frames"]==11
    assert sdk.inspect()["scenes"][0]["layers"][1]["text"]=="Orbit 9"
    monkeypatch.setattr("app.studio.timeline.planning.text_layout",
                        lambda *_: pytest.fail("reverification must use sealed cards, not host fonts"))
    report = sdk.verify("r0002")
    assert report["captions"]["A.sub"]["min_glyph_coverage"]>=.9
    assert report["authorization"]["changed_raw_spans"]==[[0,8]]
    assert sdk.apply(req,expect_plan=plan["plan_id"])["invocation_counts"]["encoded_frames"]==0


def test_anchor_only_recomputes_bridge(timeline):
    api = Studio.open(timeline)
    req = dict(schema_version=1, base_revision="r0001", operation="move_anchor", transition_id="light",
               side="outgoing", expected_center=[44.,81.], center=[58.,68.])
    with pytest.raises(StudioError) as exc:
        api.plan(dict(req,center=[0,0]))
    assert exc.value.code=="RELAY_CLIPPED"
    p=api.plan(req)
    assert p["compute_scope"]["encode"]==["relay:light"] and p["affected_frames"]==[[6,11]]
    api.apply(req, expect_plan=p["plan_id"])
    result=api.verify("r0002")
    assert result["transitions"][0]["frames"]==[6,11]
    assert result["transitions"][0]["outgoing"]["center"]==req["center"]
    assert result["comparison"]["reused_frames"]==21
    assert result["loops"][0]["frames"]==[0,23]


@pytest.mark.parametrize("first,end", [(-1,1),(0,0),(1,30),(False,2),(2,1),(0.5,1)])
def test_invalid_preview_no_side_effects(timeline, first,end):
    api = Studio.open(timeline)
    tree = snap(timeline)
    with pytest.raises(StudioError) as exc:
        api.render_range("r0001",first,end)
    assert exc.value.code=="INVALID_RANGE" and snap(timeline)==tree


def test_plan_guards_and_unchanged(timeline, subtitle):
    api = Studio.open(timeline)
    base=snap(timeline)
    same=dict(subtitle,requested_y=subtitle["expected_y"])
    p=api.plan(same)
    assert p["status"]=="unchanged"
    assert api.apply(same,expect_plan=p["plan_id"])["counts"]["encoded_frames"]==0
    with pytest.raises(StudioError) as exc:
        api.plan(dict(subtitle,scene_id="C"))
    assert exc.value.code=="SCENE_LOCKED"
    with pytest.raises(StudioError) as exc:
        api.apply(subtitle,expect_plan="0"*64)
    assert exc.value.code=="STALE_PLAN"
    with pytest.raises(StudioError) as exc:
        api.plan_restore("r0100")
    assert exc.value.code=="INVALID_RESTORE"
    with pytest.raises(StudioError) as exc:
        api.render_range("r0001",0,3,request=subtitle,expect_plan="1"*64)
    assert exc.value.code=="STALE_PLAN"
    assert snap(timeline)==base
