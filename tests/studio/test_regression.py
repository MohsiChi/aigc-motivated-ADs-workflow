"""Failures must be detected from actual bytes, including after a restart."""
import json
from pathlib import Path

import pytest
from PIL import Image

from app.studio import Studio, StudioError, render
from app.studio.media import Media
from app.studio.project import Repository, sha

pytestmark = pytest.mark.media


def _request(root):
    sdk = Studio.open(root)
    req = sdk.request("requests/raise-caption.json")
    return sdk, req, sdk.plan(req)["plan_id"]


@pytest.mark.parametrize("defect,code", [
    ("missing", "CARD_POSITION"),
    ("old", "CARD_POSITION"),
    ("empty", "GLYPH_MISSING"),
    ("no_text", "GLYPH_MISSING"),
    ("logo", "MARK_OCCLUDED"),
    ("residue", "OLD_CARD_REMAINS"),
    ("outside", "RAW_FRAME_MISMATCH"),
    ("shift", "CARD_POSITION"),
])
def test_bad_render_is_never_published(project, monkeypatch, defect, code):
    sdk, request, plan_id = _request(project)
    head = (project/"HEAD").read_bytes()
    original = render.compose
    calls = 0

    def glitch(base, layer, card):
        nonlocal calls
        calls += 1
        if calls != 3:
            return original(base, layer, card)
        if defect == "missing":
            return base
        if defect == "old":
            base.paste(card, (layer.x, request.expected_y))
            return base
        if defect == "empty":
            card = Image.new("RGB", card.size, tuple(layer.paper))
        if defect == "no_text":
            card = card.copy()
            card.paste(tuple(layer.paper), tuple(layer.glyph_box))
        if defect == "logo":
            base.paste((40, 65, 60), (300, 550, 420, 630))
        if defect == "residue":
            base.paste(card, (layer.x, request.expected_y))
        if defect == "outside":
            base.putpixel((20, 90), (250, 0, 230))
        if defect == "shift":
            base.paste(card, (layer.x, layer.y+1))
            return base
        return original(base, layer, card)

    monkeypatch.setattr(render, "compose", glitch)
    with pytest.raises(StudioError) as error:
        sdk.apply(request, expect_plan=plan_id)
    failure = error.value
    assert failure.code == code, failure.as_dict()
    assert failure.details["frame"] == 5
    run = project/failure.details["run"]
    assert json.loads((run/"failure.json").read_text("utf8"))["code"] == code
    assert (run/"failure-5.png").exists()
    assert (project/"HEAD").read_bytes() == head
    assert not (project/"revisions/r0002").exists()
    assert sdk.inspect()["head"] == "r0001"


def test_short_mux_is_caught_by_probe(project, monkeypatch):
    sdk, req, plan_id = _request(project)
    original = Media.join

    def drop(self, clips, path, spec):
        import subprocess
        original(self, clips, path, spec)
        temp = path.with_name("short.mp4")
        subprocess.run([self.ffmpeg, "-v", "error", "-nostdin", "-i", path, "-c", "copy",
                        "-frames:v", "12", temp], check=True, timeout=30)
        temp.replace(path)

    monkeypatch.setattr(Media, "join", drop)
    with pytest.raises(StudioError) as error:
        sdk.apply(req, expect_plan=plan_id)
    assert error.value.code == "FRAME_COUNT"
    assert error.value.details["actual"] == 12 and error.value.details["expected"] == 13
    assert sdk.inspect()["head"] == "r0001"


@pytest.mark.parametrize("defect", [
    "clip", "missing_plate", "missing_card", "short_final", "receipt", "parent_receipt", "evidence",
    "manifest", "report", "parent_video", "plan", "frames", "reference",
])
def test_integrity_is_rechecked_even_with_passed_report(delivery, defect):
    repo = Repository(delivery)
    sdk = Studio.open(delivery)
    snap = repo.load("r0002", repo.chain())
    d = snap.directory
    scene = snap.record.creative.scenes[1]
    assert json.loads((d/"verification.json").read_text("utf8"))["passed"] is True
    paths = dict(clip=delivery/snap.record.clips["s01"].file.path,
                 missing_plate=delivery/scene.plate.path, missing_card=delivery/scene.layers[0].card.path,
                 short_final=d/"final.mp4", receipt=d/"receipt.json", parent_receipt=d.parent/"r0001/receipt.json",
                 evidence=next(d.glob("review/*-before.png")), manifest=d/"project.json", report=d/"verification.json",
                 parent_video=d.parent/"r0001/final.mp4", plan=d/"plan.json", frames=d/"frames.json",
                 reference=delivery/scene.protected[0].reference.path)
    target = paths[defect]
    if defect.startswith("missing"):
        target.unlink()
    elif defect == "clip":
        target.write_bytes((delivery/snap.record.clips["s03"].file.path).read_bytes())
    elif defect == "short_final":
        target.write_bytes(target.read_bytes()[:-200])
    else:
        target.write_bytes(target.read_bytes()+b" ")
    with pytest.raises(StudioError) as error:
        sdk.verify("r0002")
    assert error.value.code == "INTEGRITY_ERROR"
    assert Path(error.value.details["file"]).name == target.name
    with pytest.raises(StudioError) as replay_error:
        sdk.apply(snap.plan["request"], expect_plan=snap.plan["plan_id"])
    assert replay_error.value.code == "INTEGRITY_ERROR"


def test_even_resealed_bad_video_cannot_bypass_decoding(delivery):
    """Use an actual valid but wrong delivery, updating byte hashes to reach media checks."""
    target = delivery/"revisions/r0002/final.mp4"
    target.write_bytes((delivery/"revisions/r0001/final.mp4").read_bytes())
    receipt = target.with_name("receipt.json")
    info = json.loads(receipt.read_text("utf8"))
    info["files"]["final.mp4"] = sha(target)
    receipt.write_text(json.dumps(info), encoding="utf8")
    head = delivery/"HEAD"
    data = json.loads(head.read_text("utf8"))
    data["receipt_sha256"] = sha(receipt)
    head.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(StudioError) as error:
        Studio.open(delivery).verify("r0002")
    assert error.value.code == "CLIP_MISMATCH"
    assert error.value.details["frame"] == 3


def test_swapped_review_still_blocks_publication(project, monkeypatch):
    from app.studio import review

    sdk, req, plan_id = _request(project)
    original = review.make_review

    def swap(stage, evidence, record, plan):
        original(stage, evidence, record, plan)
        start = plan["affected_frames"][0]
        images = stage/"review"
        (images/f"{start}-after.png").write_bytes((images/f"{start}-before.png").read_bytes())

    monkeypatch.setattr(review, "make_review", swap)
    with pytest.raises(StudioError) as error:
        sdk.apply(req, expect_plan=plan_id)
    assert error.value.code == "EVIDENCE_MISMATCH"
    assert error.value.details["frame"] == 3 and sdk.inspect()["head"] == "r0001"
