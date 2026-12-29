"""V1 scene order, shallow exports, sidecars, retained blockers and authorized inputs."""
import json

import pytest
from PIL import Image

from app.studio import Studio, StudioError
from app.studio.media import Media
from app.studio.models import Spec
from app.studio.project import sha, write_json
from app.studio.timeline import ingest, v1


def package():
    story = dict(topic="tea", scenes=[
        dict(scene_id=n, title=str(n), duration_s=2.02, visual="a cup", narration="Tea "+str(n))
        for n in [36, 2]])
    review = dict(passed_all=True, verdicts=[dict(scene_id=i,passed=True) for i in (36,2)])
    motion = dict(clips=[dict(scene_id=36, keyframe_path="agent/old/kf.json", clip_path="x/clip.json"),
                         dict(scene_id=2, keyframe_path="X:/old/not-trusted.png",clip_path="https://invalid.local/a.mp4")])
    return dict(id="t01", topic="Tea", status="SUCCEEDED",
                artifacts=dict(storyboard=story, generation=motion, review_report=review))


def mapping():
    return dict(schema_version=1, spec=dict(width=256,height=160,fps=[25,1]),
                assets=[dict(id="still",path="plate.png",use="render")],
                bindings=[dict(scene_id=n, source="still", content="clean", locked=False,
                               layers=[dict(id="title", kind="caption", text="$narration",
                                            x=20, y=86, width=208, height=36, font_size=20, editable_y=True)])
                          for n in [2,36]], expected_frames=101)


@pytest.fixture
def v1_source(tmp_path):
    base = tmp_path/"只读 V1"
    base.mkdir()
    Image.new("RGB",(240,160),"#39657a").save(base/"plate.png")
    write_json(base/"task.json", package())
    write_json(base/"mapping.json", mapping())
    return base


def test_task_requires_explicit_files_and_never_opens_old_paths(v1_source):
    draft, report = v1.prepare(v1_source/"task.json", None, None)
    assert not draft and report["status"]=="needs_mapping"
    assert {h["classification"] for h in report["hints"]}=={"mock_candidate","unverified"}
    assert "invalid.local" not in json.dumps(report)
    ready, info = v1.prepare(v1_source/"task.json",v1_source/"mapping.json",None)
    assert [s.v1_scene_id for s in ready.manifest.scenes]==[36,2]
    assert info["scene_order"] == [36,2]
    assert [r["frames"] for r in info["timing"]]==[51,50]
    assert ready.manifest.scenes[0].layers[0].text=="Tea 36"
    assert info["v1_gate"]=="passed"


@pytest.mark.parametrize("what", ["failed","r6","legacy","unknown_blocker","blocked_scene","narration","prompt"])
def test_blocked_task_never_approved(what, v1_source):
    raw=package()
    art=raw["artifacts"]
    report=art["review_report"]
    if what=="failed":
        raw.update(status="FAILED",error="original reason")
    if what=="r6":
        report["verdicts"][0]["findings"]=[dict(rule_id="R6",severity="MINOR",owner="script",message="gate")]
    if what=="legacy":
        report["verdicts"][1]["reasons"]=["R6 legacy"]
    if what=="unknown_blocker":
        report["verdicts"][1]["findings"]=[dict(rule_id="policy",severity="BLOCKER")]
    if what=="blocked_scene":
        art["scene_states"]={"2":"BLOCKED"}
    if what=="narration":
        art["storyboard"]["scenes"][0]["narration"]="全网首发"
    if what=="prompt":
        art["prompts"]=dict(prompts=[dict(scene_id=36, video_prompt="顶级棒")])
    path=v1_source/"bad.json"
    write_json(path,raw)
    draft, state = v1.prepare(path, v1_source/"mapping.json", None)
    assert draft is None and state["v1_gate"]=="blocked" and state["blockers"]
    if what=="failed":
        assert state["original_error"]=="original reason"
    if what=="r6":
        assert state["findings"][0]["original"]["owner"]=="script"


@pytest.mark.parametrize("what,code", [
    ("untrusted","UNSAFE_PATH"), ("mock","MOCK_SIDECAR"), ("mismatch","SOURCE_CHANGED"),
    ("dup","INVALID_MAPPING"), ("missing","INVALID_MAPPING"), ("reference","INVALID_MAPPING"),
    ("baked","BAKED_CAPTION"), ("empty","MISSING_ASSET"), ("version","INVALID_MAPPING")])
def test_unapproved_and_mock_paths_are_rejected(v1_source,what,code):
    data=mapping()
    item=data["assets"][0]
    if what=="untrusted":
        item["path"]="../plate.png"
    if what=="mock":
        item["path"]="mock.json"
        write_json(v1_source/"mock.json", dict(scene_id=36,provider="mock",type="keyframe_image"))
    if what=="mismatch":
        item["sha256"]="0"*64
    if what=="dup":
        data["bindings"].append(data["bindings"][0])
    if what=="missing":
        data["bindings"].pop()
    if what=="reference":
        item["use"]="reference_only"
    if what=="baked":
        data["bindings"][1]["content"]="baked"
    if what=="empty":
        item["path"]="absent.png"
    if what=="version":
        data["schema_version"]=14
    write_json(v1_source/"bad.json",data)
    with pytest.raises(StudioError) as err:
        v1.prepare(v1_source/"task.json", v1_source/"bad.json",None)
    assert err.value.code==code


@pytest.mark.media
def test_v1_read_only_and_portable(v1_source,tmp_path):
    before={p.name:sha(p) for p in v1_source.iterdir()}
    folder=tmp_path/"studio"
    args=dict(source=v1_source/"task.json",mapping=v1_source/"mapping.json")
    assert Studio.import_v1(folder, **args, dry_run=True)["status"]=="ready"
    assert not folder.exists()
    result=Studio.import_v1(folder,**args)
    assert result["import_report"]["scene_order"]==[36,2]
    assert before=={p.name:sha(p) for p in v1_source.iterdir()}
    v1_source.rename(tmp_path/"old")
    sdk = Studio.open(folder)
    assert sdk.inspect()["scenes"][0]["id"]=="s36"
    report=sdk.verify("r0001")
    assert report["captions"]["s36.title"]["frames_checked"]==51
    assert report["media"]["frames"]==101


@pytest.mark.media
def test_flat_export_reports_unknown_and_keeps_baked_pixels(tmp_path):
    base=tmp_path/"export"
    (base/"06_final").mkdir(parents=True)
    write_json(base/"00_task.json",dict(task_id="X",topic="One track",status="SUCCEEDED",artifacts_index=["storyboard"]))
    tools=Media.discover()
    spec=Spec(width=256,height=160,fps=[25,1])
    tools.encode(base/"06_final/final.mp4",[Image.new("RGB",spec.size,(15,26+i,170)) for i in range(5)],spec)
    data=mapping()
    data.update(expected_frames=5,assets=[dict(id="stream",path="06_final/final.mp4",use="render")],
                bindings=[dict(source="stream",content="baked",locked=False,layers=[
                    dict(id="new",kind="caption",text="Only new text",x=25,y=92,width=206,height=40,
                         font_size=16,editable_y=True)])])
    write_json(base/"mapping.json",data)
    scan=Studio.import_v1(None,base,dry_run=True)
    assert scan["track"]=="flattened" and scan["v1_gate"]=="unknown"
    assert scan["hints"][0]["classification"]=="baked"
    with pytest.raises(StudioError) as exc:
        Studio.import_v1(base/"new",base,mapping=base/"mapping.json")
    assert exc.value.code=="READ_ONLY_SOURCE" and not (base/"new").exists()
    root=tmp_path/"flat"
    Studio.import_v1(root,base,mapping=base/"mapping.json")
    sdk=Studio.open(root)
    state=sdk.inspect()
    assert len(state["scenes"])==1
    assert state["origin"]["editability"][0]["original_layers"]=="inseparable"
    assert state["origin"]["editability"][0]["editable"]==["new"]
    result=sdk.review(dict(schema_version=1,revision="r0001",rule_id="editorial",frames=[0,5],
                           action="accept",author="fixture",note="accept"))
    assert result["state"]=="verified"


@pytest.mark.media
def test_audio_requires_discard_opt_in(tmp_path):
    from app.studio.media import _command
    from app.studio.timeline.schema import Source

    tools=Media.discover()
    path=tmp_path/"mute.mp4"
    _command([tools.ffmpeg,"-v","error","-f","lavfi","-i","color=black:s=120x64:r=25",
              "-f","lavfi","-i","anullsrc","-t","0.32","-c:v","libx264","-c:a","aac",str(path)])
    item=Source(id="mp",path=path.name,use="render")
    with pytest.raises(StudioError) as exc:
        ingest.identify(path,item,tools)
    assert exc.value.code=="AUDIO_POLICY"
    info=ingest.identify(path,item.model_copy(update=dict(audio="discard")),tools)
    assert info.info["audio_streams"]==1 and info.info["audio_policy"]=="discard"
