
import pytest
from PIL import Image

from app.studio import Studio, StudioError
from app.studio.__main__ import dispatch
from app.studio.project import sha

pytestmark = pytest.mark.media


def request(asset):
    return dict(schema_version=1, base_revision="r0001", operation="add_overlay", scene_id="A",
                layer=dict(kind="image", id="corner", asset=asset, x=6, y=6, start=0, end=5))


def test_catalog_and_reference_permissions(timeline,tmp_path):
    sdk = Studio.open(timeline)
    before = sha(timeline/"HEAD")
    existing = sdk.asset_list()["assets"]
    assert next(a for a in existing if a["use"]=="reference_only")["path"] is None
    file = tmp_path/"追加标识.png"
    Image.new("RGBA",(21,31),(212,84,90,173)).save(file)
    record = dispatch(["asset","add","--root",str(timeline),"--source",str(file),
                       "--id","look","--use","reference_only"])
    assert record["path"] is None and not (timeline/"objects"/sha(file)).exists()
    with pytest.raises(StudioError) as exc:
        sdk.plan(request("look"))
    assert exc.value.code=="ASSET_USE"
    added = sdk.asset_add(file,"brand",use="render")
    assert sha(timeline/added["path"])==sha(file)
    with pytest.raises(StudioError) as exc:
        sdk.asset_add(file,"brand",use="render")
    assert exc.value.code=="ASSET_EXISTS"
    file.unlink()
    assert len(dispatch(["asset","list","--root",str(timeline)])["assets"])==len(existing)+2
    req = request("brand")
    with pytest.raises(StudioError) as exc:
        sdk.plan(dict(req,scene_id="B"))
    assert exc.value.code=="OVERLAY_NOT_ALLOWED"
    with pytest.raises(StudioError) as exc:
        sdk.plan(dict(req,layer=dict(req["layer"],height=20,width=20)))
    assert exc.value.code=="NON_UNIFORM_SCALE"
    p=sdk.plan(req)
    assert p["compute_scope"]["encode"]==["body:A"]
    assert p["estimated_encoded_frames"]==6
    preview = sdk.render_range("r0001",0,6,request=req,expect_plan=p["plan_id"])
    assert sha(timeline/"HEAD")==before and preview["proxy"]
    sdk.apply(req,expect_plan=p["plan_id"])
    report=sdk.verify("r0002")
    assert report["authorization"]["changed_raw_spans"]==[[0,5]]
    assert report["authorization"]["raw_outside_changed_pixels"]==0
    assert "corner" in {l["id"] for l in sdk.inspect()["scenes"][0]["layers"]}
    assert sdk.asset_list()["assets"][-1]["use"]=="reference_only"


def test_overlay_text_insertion_and_gate(timeline):
    studio=Studio.open(timeline)
    layer=dict(id="title",kind="caption",text="Rise",x=138,y=40,width=85,height=28,font_size=17)
    req=dict(request("unused"),layer=layer)
    with pytest.raises(StudioError) as exc:
        studio.plan(dict(req,layer=dict(layer,text="最强")))
    assert exc.value.code=="V1_BLOCKER"
    plan=studio.plan(req)
    studio.apply(req,expect_plan=plan["plan_id"])
    assert "A.title" in studio.verify("r0002")["captions"]


def test_staged_file_must_still_match_plan(timeline,tmp_path):
    sdk=Studio.open(timeline)
    file=tmp_path/"mark.png"
    Image.new("RGB",(18,18),"red").save(file)
    asset=sdk.asset_add(file,"stamp",use="render")
    req=request("stamp")
    p=sdk.plan(req)
    (timeline/asset["path"]).write_bytes(b"changed")
    with pytest.raises(StudioError) as exc:
        sdk.apply(req,expect_plan=p["plan_id"])
    assert exc.value.code=="INTEGRITY_ERROR"
    assert sdk.inspect()["head"]=="r0001"
