"""Exercise the real H.264 path, recovery, old-price detection and an offline handoff."""
import shutil

import pytest
from PIL import Image, ImageChops

from app.studio import Campaign, Studio, StudioError
from app.studio.__main__ import dispatch
from app.studio.campaign.constraints import artwork
from app.studio.campaign.drawing import SHOTS, VARIANTS
from app.studio.campaign.pixels import inspect_rgb
from app.studio.campaign.repository import paths, segment
from app.studio.campaign.schema import spec
from app.studio.media import Media
from app.studio.project import sha, write_json

pytestmark = pytest.mark.media


def request(op, base="r0001", budget=100, **kwargs):
    return dict(schema_version=1, operation=op, base_revision=base, max_encoded_frames=budget, **kwargs)


MOVE = request("move_caption", variant="A-v", expected_offset=0, offset=-40, budget=5)
PRICE = request("change_price", base="r0002", expected_price="early", price="late", budget=8)


def apply(sdk, req):
    return sdk.apply(req, expect_plan=sdk.plan(req)["plan_id"])


def fails(code, fn):
    with pytest.raises(StudioError) as caught:
        fn()
    assert caught.value.code == code


@pytest.fixture(scope="module")
def revisions(cold, tmp_path_factory):
    root = shutil.copytree(cold, tmp_path_factory.mktemp("batch")/"pass")
    sdk = Campaign(root)
    assert apply(sdk, MOVE)["counts"]["protected_frames"] == 73
    assert apply(sdk, PRICE)["counts"]["protected_frames"] == 54
    return root


def test_generic_open_recognizes_campaign_without_coercing_old_data(cold):
    assert isinstance(Studio.open(cold), Campaign)
    assert dispatch(["inspect", "--root", str(cold)])["format"] == "campaign/3"


def test_cli_rejects_escaping_requests(cold):
    fails("UNSAFE_PATH", lambda: dispatch(["campaign", "plan", "--root", str(cold),
                                           "--request", "../price.json"]))


def test_cli_dry_plan_and_stale_guard(studio):
    root = studio.repo.root
    write_json(root/"move.json", MOVE)
    args = ["--root", str(root), "--request", "move.json"]
    plan = dispatch(["campaign", "plan", *args])
    assert plan["changed"] == {"A-v": ["detail"]}
    before = sha(root/"HEAD")
    fails("STALE_PLAN", lambda: dispatch(["campaign", "apply", *args, "--expect-plan", "0"*64]))
    assert sha(root/"HEAD") == before
    fails("STALE_PLAN", lambda: studio.plan(PRICE))


def test_exact_reuse_at_frame_level(revisions):
    repo = Campaign(revisions).repo
    a, b, c = (repo.load(f"r000{i}") for i in range(1, 4))
    for v in VARIANTS:
        changed = lambda x, y: {i for i in range(13) if x.frames[v][i] != y.frames[v][i]}
        assert changed(a, b) == (set(range(4, 9)) if v == "A-v" else set())
        assert changed(b, c) == set(range(9, 13))
        assert sha(a.cover(v)) == sha(b.cover(v))
        assert (sha(b.cover(v)) != sha(c.cover(v))) == (v in ("B-s", "C-v"))
        if v != "A-v":
            assert sha(a.video(v)) == sha(b.video(v))
    assert c.receipt["counts"]["cover_calls"] == 2
    assert c.receipt["counts"]["masked_frame_comparisons"] == 24
    assert b.receipt["counts"]["mux_calls"] == 1


def test_replay_from_history_does_not_publish(revisions):
    s = Campaign(revisions)
    first = s.repo.load("r0002")
    answer = s.apply(MOVE, expect_plan=first.plan["plan_id"])
    assert answer["replayed"] and not any(answer["invocation_counts"].values())
    assert s.inspect()["head"] == "r0003"
    fails("STALE_PLAN", lambda: s.apply(dict(MOVE, offset=-36), expect_plan=first.plan["plan_id"]))


def test_nonmatching_price_present_in_decoded_clip(revisions):
    s = Campaign(revisions)
    snap = s.repo.load()
    art = artwork(snap.doc, paths(s.repo.root, snap.doc))
    clip = segment(s.repo.root, snap.segments[snap.refs["A-s"]["offer"]])
    wrong = {"price": "early"}
    report = inspect_rgb(Media.discover(), clip, art, "A-s", "offer", wrong, enforce=False)
    assert report["alternatives_visible"]["late"] == 4
    fails("PIXEL_MISMATCH", lambda: inspect_rgb(Media.discover(), clip, art, "A-s", "offer", wrong))


def test_logo_move_and_restore_use_approved_objects(revisions, tmp_path):
    s = Campaign(shutil.copytree(revisions, tmp_path/"squares"))
    result = apply(s, request("protect_square_logo", "r0003", 4, exclusion=[141, 29, 356, 113]))
    assert result["counts"]["mux_calls"] == 3 and result["counts"]["cover_calls"] == 1
    assert result["counts"]["masked_frame_comparisons"] == 12
    after = s.repo.load()
    assert after.plan["covers"] == ["B-s"]
    original = s.repo.load("r0001")
    restored = apply(s, request("restore", "r0004", 0, revision="r0001"))
    assert restored["revision"] == "r0005" and restored["counts"]["encoded_frames"] == 0
    assert s.repo.load().frames == original.frames
    assert s.inspect()["history"] == ["r0005", "r0004", "r0003", "r0002", "r0001"]


def test_malformed_material_or_published_output_never_reused(studio):
    snap = studio.repo.load()
    logo = paths(studio.repo.root, snap.doc)["logo"]
    data = logo.read_bytes()
    logo.write_bytes(data[:-2])
    fails("INTEGRITY_ERROR", lambda: studio.plan(MOVE))
    logo.write_bytes(data)
    snap.cover("C-v").write_bytes(b"unrelated")
    fails("INTEGRITY_ERROR", lambda: studio.verify())
    assert studio.repo.head().revision == "r0001"


def test_render_failure_keeps_parent_and_leaves_failure(studio, monkeypatch):
    plan = studio.plan(MOVE)
    old = Media.encode

    def bad(self, path, frames, canvas):
        def damaged():
            for image in frames:
                # An unauthorised pixel very close to the caption but outside both actual cards.
                image.putpixel((10, 1000), (255, 0, 0))
                yield image
        return old(self, path, damaged(), canvas)

    monkeypatch.setattr(Media, "encode", bad)
    fails("OUTSIDE_MASK", lambda: studio.apply(MOVE, expect_plan=plan["plan_id"]))
    assert studio.repo.head().revision == "r0001"
    assert any(studio.repo.root.glob("runs/*/failure.json"))


def test_price_tamper_rejected_before_commit(studio, monkeypatch):
    request_price = dict(PRICE, base_revision="r0001")
    plan = studio.plan(request_price)
    from app.studio.campaign.drawing import Artwork
    old = Artwork.frames

    def stale(self, variant, shot, **options):
        if shot == "offer":
            options["price"] = "early"
        return old(self, variant, shot, **options)

    monkeypatch.setattr(Artwork, "frames", stale)
    fails("PIXEL_MISMATCH", lambda: studio.apply(request_price, expect_plan=plan["plan_id"]))
    assert studio.repo.head().revision == "r0001"


def test_handoff_reopens_only_copied_files(revisions, tmp_path):
    source = Campaign(shutil.copytree(revisions, tmp_path/"editable"))
    out = tmp_path/"drop"
    result = source.export(out)
    assert result["decoded_frames"] == 78 and result["covers_verified"] == 6
    assert result["other_price_hits"] == 0 and result["referenced_price_frames"] == 24
    relocated = out.rename(tmp_path/"验收 空格")
    source.repo.root.rename(tmp_path/"原工程已离线")
    fresh = tmp_path/"new"
    answer = Campaign(relocated).branch(fresh)
    assert answer["origin"] == result["receipt"]
    s = Campaign.open(fresh)
    assert len(s.inspect()["history"]) == 1
    chosen = request("select_cover", "r0003", 0, variant="A-v", expected_frame=3, frame=8)
    copy = apply(s, chosen)
    assert copy["counts"]["cover_calls"] == 1 and copy["counts"]["mux_calls"] == 0
    assert copy["counts"]["protected_frames"] == 78
    assert s.repo.load().project["covers"]["A-v"]["frame"] == 8
    extras = relocated/"forgotten.tmp"
    extras.write_bytes(b"unexpected")
    fails("INTEGRITY_ERROR", lambda: Campaign.verify_export(relocated))
    extras.unlink()
    (relocated/"covers/A-v.png").write_bytes(b"wrong")
    fails("INTEGRITY_ERROR", lambda: Campaign.verify_export(relocated))


def test_export_disallows_overwriting_or_writing_inside_the_project(studio, tmp_path):
    fails("NOT_EMPTY", lambda: studio.export(tmp_path))
    fails("NOT_EMPTY", lambda: studio.export(studio.repo.root/"sub"))


def test_approval_only_for_actual_affected_set(studio, tmp_path):
    media = Media.discover()
    base = studio.repo.load()
    folder = tmp_path/"candidate"
    folder.mkdir()
    art = artwork(base.doc, paths(studio.repo.root, base.doc))
    for variant in VARIANTS:
        shutil.copyfile(base.video(variant), folder/(variant+".mp4"))
    fails("INCONCLUSIVE", lambda: studio.diagnose(folder, variant="A-v", frame=6))
    assert not studio.inspect()["pending"]["interrupted_runs"]
    assert list(studio.repo.root.glob("runs/*/failure.json"))
    # A subset fails. A correct implementation must not manufacture findings for clean peers.
    broken = tmp_path/"broken.mp4"

    def corrupt():
        for at in range(5):
            v = art.layout("A-v", "detail", at)
            frame = art.draw(v)
            if at in (0, 2, 3):
                b = art.landmark(v)
                frame.paste(ImageChops.invert(frame.crop(b)), b[:2])
            yield frame

    media.encode(broken, corrupt(), spec("A-v"))
    for variant in ("A-v", "C-v"):
        parts = [segment(studio.repo.root, base.segments[base.refs[variant][shot]])
                 if shot != "detail" else broken for shot in SHOTS]
        movie = folder/(variant+".mp4")
        movie.unlink()
        media.join(parts, movie, spec(variant))
    case = studio.diagnose(folder, variant="A-v", frame=6)
    assert case["affected"] == ["A-v", "C-v"]
    assert [r["frames"] for r in case["findings"]] == [[4, 5], [6, 8]]*2
    assert len({f["evidence"] for f in case["findings"]}) == 4
    assert not studio.inspect()["pending"]["interrupted_runs"]
    assert studio.repo.head().revision == "r0001"
    req = request("repair_effect", budget=0, case_id=case["case_id"], approved_variants=["A-v"])
    fails("APPROVAL_SCOPE", lambda: studio.plan(req))
    fails("APPROVAL_SCOPE", lambda: studio.plan(dict(req, approved_variants=list(VARIANTS))))
    approved = dict(req, approved_variants=["A-v", "C-v"])
    repair = apply(studio, approved)
    assert repair["counts"]["encoded_frames"] == 0 and repair["counts"]["protected_frames"] == 78
    assert studio.repo.load().frames == base.frames
    assert (studio.repo.load().directory/"evidence"/"C-v.png").exists()
    assert (studio.repo.load().directory/"evidence"/"C-v-6.png").exists()


def test_wrong_cover_written_during_build_never_advances_head(studio, monkeypatch):
    real_save = Image.Image.save

    def faulty_save(self, dest, *args, **kwargs):
        if getattr(dest, "name", "") == "A-v.png":
            self.putpixel((2, 4), (255, 9, 233))
        return real_save(self, dest, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "save", faulty_save)
    change = request("select_cover", budget=0, variant="A-v", expected_frame=3, frame=8)
    fails("COVER_MISMATCH", lambda: apply(studio, change))
    assert studio.repo.head().revision == "r0001"


def test_low_confidence_ocr_is_not_approval(cold, monkeypatch):
    class Uncertain:
        def __init__(self, path):
            pass

        def read(self, frame, region):
            return dict(text="27", status="unknown", confidence=.3)

    monkeypatch.setattr("app.studio.campaign.ocr.PriceReader", Uncertain)
    fails("OCR_REVIEW", lambda: Campaign(cold).verify(ocr_model="local.onnx"))
