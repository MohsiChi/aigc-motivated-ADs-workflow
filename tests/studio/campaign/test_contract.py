from types import SimpleNamespace
import json

import pytest
from PIL import Image

from app.studio import BrandKit, Campaign, ProductFacts, StudioError
from app.studio.__main__ import dispatch
from app.studio.campaign.constraints import artwork
from app.studio.campaign.diagnosis import intervals
from app.studio.campaign.drawing import VARIANTS
from app.studio.campaign.ocr import PriceReader
from app.studio.campaign.planning import make
from app.studio.campaign.repository import read_sources
from app.studio.campaign.schema import parse


def expect(code, fn):
    with pytest.raises(StudioError) as caught:
        fn()
    assert caught.value.code == code
    json.dumps(caught.value.as_dict(), ensure_ascii=False)


def test_import_contract_and_help(kit):
    file, values = kit
    assert BrandKit.model_validate(values["brand"]).logo == "logo"
    assert ProductFacts.model_validate(values["facts"]).price("early").amount == 27
    help_info = dispatch(["campaign", "--help"])
    assert help_info["required"]["plan"] == ("root", "request")
    assert any("relative to --root" in note for note in help_info["notes"])
    assert len(dispatch(["campaign", "schema"])["request"]["oneOf"]) == 6
    expect("USAGE", lambda: dispatch(["campaign", "plan", "--root", "a", "--request", "x", "--request", "y"]))
    assert dispatch(["campaign", "create", "--manifest", str(file), "--dry-run"])["status"] == "validated"


def test_dry_run_no_root_no_media(kit, tmp_path, monkeypatch):
    file, _ = kit
    dest = tmp_path/"unused"
    monkeypatch.setattr("app.studio.media.Media.discover", lambda: pytest.fail("dry run spawned FFmpeg"))
    result = Campaign.create(dest, file, dry_run=True)
    assert not dest.exists() and result["geometry"]["references_checked"] == 78
    assert set(result["geometry"]["covers"]) == set(VARIANTS)


@pytest.mark.parametrize("path,value,code", [
    ("schema_version", True, "INVALID_CAMPAIGN"),
    ("extra", True, "INVALID_CAMPAIGN"),
    ("facts.prices.0.approved", False, "UNAPPROVED_PRICE"),
    ("facts.prices.0.approved", "true", "INVALID_CAMPAIGN"),
    ("facts.prices.0.source", "", "INVALID_CAMPAIGN"),
    ("facts.prices.0.effective", "2022-99", "INVALID_CAMPAIGN"),
    ("facts.prices.1.id", "early", "INVALID_CAMPAIGN"),
    ("facts.prices.1.effective", "2022-10", "INVALID_CAMPAIGN"),
    ("facts.prices.1.amount", 5.2, "INVALID_CAMPAIGN"),
    ("facts.approved_claims.0", "全网首发", "R6"),
    ("facts.hooks.A", "最强配置", "R6"),
    ("facts.headline", "顶级", "R6"),
    ("facts.headline", "限时 US$35", "UNBOUND_PRICE"),
    ("facts.hooks.B", "首发价 ３５ 美元", "UNBOUND_PRICE"),
    ("facts.category", "200 USD", "UNBOUND_PRICE"),
    ("facts.approved_claims.2", "仅售￥399", "UNBOUND_PRICE"),
    ("assets.logo.use", "reference_only", "UNAPPROVED_ASSET"),
    ("assets.raw.kind", "font", "UNAPPROVED_ASSET"),
    ("brand.fonts.latin", "none", "UNAPPROVED_ASSET"),
    ("covers.A-s", 13, "INVALID_CAMPAIGN"),
    ("covers.B-v", False, "INVALID_CAMPAIGN"),
    ("facts.landmark", [0, 0, 880, 60], "BAD_PHOTO"),
    ("assets.raw.path", "../other.png", "UNSAFE_PATH"),
    ("assets.raw.path", "D:/x.png", "UNSAFE_PATH"),
    ("assets.raw.path", "https://malformed", "UNSAFE_PATH"),
    ("assets.raw.sha256", "0"*64, "INTEGRITY_ERROR"),
    ("brand.safe_px", 91, "LAYOUT_REJECTED"),
    ("covers.A-v", 0, "COVER_REJECTED"),
    ("covers.B-v", 1, "COVER_REJECTED"),
])
def test_invalid_fact_rule_or_asset(kit, path, value, code):
    file, fields = kit
    keys = [int(k) if k.isdigit() else k for k in path.split(".")]
    for key in keys[:-1]:
        fields = fields[key]
    fields[keys[-1]] = value
    file.write_text(json.dumps(kit[1]), "utf8")
    expect(code, lambda: Campaign.create(None, file, dry_run=True))


def test_reject_empty_logo_and_unknown_ocr(kit, tmp_path):
    from app.studio.project import sha

    file, fields = kit
    logo = file.parent/"brand.png"
    Image.new("RGBA", (192, 52)).save(logo)
    fields["assets"]["logo"]["sha256"] = sha(logo)
    file.write_text(json.dumps(fields), "utf8")
    expect("BAD_LOGO", lambda: Campaign.create(None, file, dry_run=True))
    expect("OCR_UNAVAILABLE", lambda: PriceReader(tmp_path/"missing.onnx"))
    expect("FLATTENED_SOURCE", lambda: Campaign.create(None, tmp_path/"flat.mp4", dry_run=True))


@pytest.fixture()
def draft(fixture_file):
    doc, paths = read_sources(fixture_file)
    art = artwork(doc, paths)
    media = SimpleNamespace(versions={"test": "mock"})
    first = make(doc, art, media)
    prev = SimpleNamespace(revision="r0001", settings=first.settings, receipt_hash="b"*64,
                           segments={k: {} for k in first.plan["consumers"]}, refs=first.plan["refs"],
                           project={"engine": first.plan["engine"]})
    return first, prev, media


def edit(draft, op, **kw):
    first, prev, media = draft
    req = parse(dict(operation=op, schema_version=1, base_revision="r0001",
                     max_encoded_frames=kw.pop("budget", 100), **kw))
    return make(first.doc, first.art, media, previous=prev, req=req)


def test_plan_single_override_does_not_poison_template(draft):
    initial = draft[0].plan
    assert len(initial["consumers"]) == 10 and initial["budget"]["encoded_frames"] == 42
    plan = edit(draft, "move_caption", variant="A-v", expected_offset=0, offset=-40).plan
    assert plan["changed"] == {"A-v": ["detail"]} and not plan["covers"]
    assert plan["budget"]["encoded_frames"] == 5
    assert plan["refs"]["B-v"]["detail"] == initial["refs"]["A-v"]["detail"]
    assert draft[1].settings.offsets == {}


def test_plan_shared_price_filters_covers(draft):
    p = edit(draft, "change_price", expected_price="early", price="late").plan
    assert len(p["render"]) == 2 and p["budget"]["encoded_frames"] == 8
    assert set(p["covers"]) == {"B-s", "C-v"}
    assert all(shots == ["offer"] for shots in p["changed"].values())
    low = edit(draft, "change_price", expected_price="early", price="late", budget=8)
    assert low.plan["plan_id"] != p["plan_id"] and low.plan["refs"] == p["refs"]


def test_square_scope_and_cover_only(draft):
    p = edit(draft, "protect_square_logo", exclusion=[141, 29, 356, 113]).plan
    assert p["remux"] == ["A-s", "B-s", "C-s"]
    assert p["covers"] == ["B-s"] and len(p["render"]) == 1
    c = edit(draft, "select_cover", variant="A-v", expected_frame=3, frame=8, budget=0).plan
    assert c["covers"] == ["A-v"] and not c["render"] and not c["remux"]


@pytest.mark.parametrize("operation,params,code", [
    ("delete", {}, "INVALID_REQUEST"),
    ("change_price", dict(expected_price="early", price="new"), "UNAPPROVED_PRICE"),
    ("change_price", dict(expected_price="late", price="early"), "VALUE_CHANGED"),
    ("change_price", dict(expected_price="early", price="late", budget=7), "BUDGET_EXCEEDED"),
    ("move_caption", dict(variant="A-v", expected_offset=0, offset=True), "INVALID_REQUEST"),
    ("move_caption", dict(variant="A-v", expected_offset=9, offset=0), "VALUE_CHANGED"),
    ("move_caption", dict(variant="A-v", expected_offset=0, offset=0), "NO_CHANGE"),
    ("move_caption", dict(variant="A-v", expected_offset=0, offset=-200), "LAYOUT_REJECTED"),
    ("select_cover", dict(variant="A-v", expected_frame=3, frame=1), "COVER_REJECTED"),
    ("select_cover", dict(variant="A-v", expected_frame=0, frame=3), "VALUE_CHANGED"),
    ("select_cover", dict(variant="A-v", expected_frame=3, frame=13), "INVALID_FRAME"),
    ("protect_square_logo", dict(exclusion=[-1, 0, 23, 75]), "BAD_EXCLUSION"),
    ("protect_square_logo", dict(exclusion=[6, 6, 42, 88]), "NO_CONFLICT"),
    ("protect_square_logo", dict(exclusion=[0, 0, 958, 460]), "LAYOUT_REJECTED"),
])
def test_plan_refusal(draft, operation, params, code):
    expect(code, lambda: edit(draft, operation, **params))


def test_unauthorized_price_cannot_be_selected(draft):
    draft[0].doc.facts.prices[1].approved = False
    expect("UNAPPROVED_PRICE", lambda: edit(draft, "change_price", expected_price="early", price="late"))


def test_merged_events_are_half_open():
    assert intervals(range(100)) == [[0, 100]]
    assert intervals([1, 2, 4, 5, 6, 8]) == [[1, 3], [4, 7], [8, 9]]
    assert intervals([]) == []
