"""Failures on real clips and interrupted writes must never replace a known-good revision."""

import pytest
from PIL import Image

from app.studio import Studio, StudioError
from app.studio.media import Media
from app.studio.models import Spec
from app.studio.project import Repository, read_json, sha, write_json
from app.studio.timeline import render

pytestmark = pytest.mark.media


@pytest.mark.parametrize("what,code", [("blank","GLYPH_MISSING"), ("light","RELAY_JUMP"),
                                      ("single_pixel","RAW_FRAME_MISMATCH")])
def test_render_faults_have_separate_run_evidence(timeline, monkeypatch, subtitle, what, code):
    sdk = Studio.open(timeline)
    plan = sdk.plan(subtitle)
    head = sha(timeline/"HEAD")
    parent = sha(timeline/"revisions/r0001/final.mp4")
    original = render.paint
    index = 7 if what=="light" else 3

    def fault(frame):
        actual = original(frame)
        if frame.index == index:
            if what=="blank":
                actual.paste((250,248,230), (35,100,205,134))
            if what=="light":
                actual.paste((15,32,58), (33,62,159,98))
            if what=="single_pixel":
                actual.putpixel((6,5), (198,182,202))
        return actual

    monkeypatch.setattr(render,"paint",fault)
    with pytest.raises(StudioError) as err:
        sdk.apply(subtitle,expect_plan=plan["plan_id"])
    assert err.value.code==code
    evidence=err.value.details["finding"]
    assert evidence["frames"]==[index,index+1]
    assert evidence["revision"]=="r0002" and evidence["stage"]=="candidate"
    assert sha(timeline/evidence["image"])==evidence["image_sha256"]
    assert sha(timeline/"HEAD")==head and sha(timeline/"revisions/r0001/final.mp4")==parent
    assert not (timeline/"revisions/r0002").exists()
    assert read_json(timeline/err.value.details["run"]/"failure.json")["details"]["finding"]==evidence


def test_restore_crash_leaves_receipt_chain_intact(timeline, monkeypatch, subtitle):
    sdk=Studio.open(timeline)
    sdk.apply(subtitle,expect_plan=sdk.plan(subtitle)["plan_id"])
    head=sha(timeline/"HEAD")
    previous=sha(timeline/"revisions/r0002/final.mp4")
    p=sdk.plan_restore("r0001")
    assert p["estimated_encoded_frames"]==0
    def crash(self, new):
        raise OSError("write failed")
    with monkeypatch.context() as patch:
        patch.setattr(Repository,"_replace_head",crash)
        with pytest.raises(StudioError) as err:
            sdk.restore("r0001",expect_plan=p["plan_id"])
    assert err.value.code=="IO_ERROR"
    assert sha(timeline/"HEAD")==head and sha(timeline/"revisions/r0002/final.mp4")==previous
    new=Studio.open(timeline)
    assert new.inspect()["pending"]["orphan_revisions"]==["r0003"]
    with pytest.raises(StudioError) as exc:
        new.verify("r0003")
    assert exc.value.code=="UNCOMMITTED_REVISION"
    done=new.restore("r0001", expect_plan=p["plan_id"])
    assert done["counts"]["encoded_frames"]==0 and done["counts"]["mux_calls"]==0
    assert new.inspect()["pending"]["orphan_revisions"]==[]
    assert sha(timeline/done["video"])==sha(timeline/"revisions/r0001/final.mp4")


@pytest.mark.parametrize("file", ["receipt.json","project.json","final.mp4","verification.json",
                                  "review/loop-1.mp4","frames.json","review/index.html","plate","source"])
def test_tamper_never_silently_falls_back(timeline,file,subtitle):
    sdk=Studio.open(timeline)
    snap=sdk.inspect()
    if file in ("plate","source"):
        asset=(snap["scenes"][0]["plate"] if file=="plate" else snap["assets"][0])
        path=timeline/"objects"/asset["sha256"]/("plate.mkv" if file=="plate" else "source.image")
    else:
        path=timeline/"revisions/r0001"/file
    assert path.is_file()
    data=path.read_bytes()
    path.write_bytes(data[:-1]+bytes([data[-1]^1]))
    for call in (lambda:sdk.verify("r0001"),lambda:sdk.plan(subtitle)):
        with pytest.raises(StudioError) as exc:
            call()
        assert exc.value.code=="INTEGRITY_ERROR"
        assert path.name in exc.value.details["file"]


def test_fractional_fps_trim_and_unavailable_footage(tmp_path):
    source=tmp_path/"source"
    source.mkdir()
    spec=Spec(width=96,height=96,fps=[24000,1001])
    tools=Media.discover()
    tools.encode(source/"a.mp4",[Image.new("RGB",spec.size,(32+8*i,66,34)) for i in range(18)],spec)
    doc=dict(schema_version=1,title="Frames",spec=spec.model_dump(),expected_frames=14,
             assets=[dict(id="A",path="a.mp4",use="render")],
             scenes=[dict(id="X",source="A",first_frame=5,length=9),
                     dict(id="Y",source="A",first_frame=1,length=5)])
    write_json(source/"manifest.json",doc)
    sdk=Studio
    working=tmp_path/"ntsc"
    api=sdk.create(working,source/"manifest.json")
    assert api["status"]=="verified"
    report=sdk.open(working).verify("r0001")
    assert report["media"]["frames"]==14 and report["media"]["fps"]=="24000/1001"
    assert report["media"]["last_pts"]==13*1001*512
    doc["scenes"][1]["first_frame"]=17
    write_json(source/"too_short.json",doc)
    with pytest.raises(StudioError) as scan:
        sdk.create(tmp_path/"failed", source/"too_short.json", dry_run=True)
    assert scan.value.code == "INSUFFICIENT_FOOTAGE" and not (tmp_path/"failed").exists()
    with pytest.raises(StudioError) as exc:
        sdk.create(tmp_path/"failed",source/"too_short.json")
    assert exc.value.code=="INSUFFICIENT_FOOTAGE"
    assert not (tmp_path/"failed/HEAD").exists()
