"""Regression checks on independently copied bundles and fine-grained edits."""
import json
from contextlib import closing
from html.parser import HTMLParser
from urllib.parse import urlsplit

import pytest

from app.studio import Studio, StudioError
from app.studio.media import Media
from app.studio.project import Repository
from app.studio.visual import PixelCheck

pytestmark = pytest.mark.media


class Dependencies(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls, self.videos = [], []

    def handle_starttag(self, tag, attrs):
        for name, url in attrs:
            if name in ("src", "href", "poster"):
                self.urls.append(url)
            if tag == "video" and name == "src":
                self.videos.append(url)


def test_offline_links_are_complete_and_portable(delivery):
    inspect = Studio.open(delivery).inspect()
    page = delivery/inspect["artifacts"]["review"]
    html = page.read_text("utf8")
    links = Dependencies()
    links.feed(html)
    assert "http:" not in html and "https:" not in html and "file:" not in html
    assert len(links.videos) == 2
    assert "冲突示意" in html and "仅供审片" in html
    for url in links.urls:
        parsed = urlsplit(url)
        assert not parsed.scheme and not parsed.netloc
        if parsed.path:
            target = (page.parent/parsed.path).resolve()
            assert target.is_relative_to(delivery) and target.is_file()
        else:
            assert f'id="{parsed.fragment}"' in html
    assert {str((page.parent/name).resolve().relative_to(delivery).as_posix()) for name in links.videos} == {
        "revisions/r0001/final.mp4", "revisions/r0002/final.mp4"}
    for i in (3, 6, 8):
        for variant in ("before", "request", "after"):
            assert (page.parent/f"{i}-{variant}.png").is_file()
            assert (page.parent/f"{i}-{variant}-zoom.png").is_file()
    for i in (2, 3, 8, 9):
        for variant in ("before", "after"):
            assert (page.parent/f"{i}-{variant}.png").is_file()


def test_one_pixel_move_is_accepted_without_allowing_residue(project):
    # 4:2:0 chroma bleed in the one-pixel gap is expected even on a correct frame.
    sdk = Studio.open(project)
    req = sdk.request("requests/raise-caption.json")
    req = req.model_copy(update={"requested_y": req.expected_y-1, "resolution": "reject"})
    edit = sdk.apply(req, expect_plan=sdk.plan(req)["plan_id"])
    assert edit["summary"]["comparison"]["outside_changed_pixels"] == 0
    report = sdk.verify("r0002")
    assert report["visual"]["max_old_luma_mae"]["value"] <= report["visual"]["thresholds"]["max_edge_luma_mae"]
    assert report["comparison"]["changed_frames"] == 6


def test_small_moves_near_both_limits_and_mark(project, tmp_path):
    repo = Repository(project)
    p = repo.load("r0001", repo.chain()).record.creative
    scene = p.scenes[1]
    layer = scene.layers[0]
    media = Media.discover()
    check = PixelCheck(repo, scene)
    with closing(media.rgb(repo.path(scene.plate.path), p.spec)) as frames:
        plate = next(frames)
    cases = [(64, 65), (419, 417), (446, 445), (654, 655), (655, 654),
             (957, 960), (961, 960), (1011, 1010), (1053, 1054), (1080, 1079)]

    def compose():
        for new, _ in cases:
            base = plate.copy()
            base.paste(check.card, (layer.x, new))
            yield base

    path = tmp_path/"near.mp4"
    media.encode(path, compose(), p.spec)
    with closing(media.rgb(path, p.spec)) as frames:
        for i, (frame, (new, old)) in enumerate(zip(frames, cases, strict=True)):
            layer.y = new
            previous = layer.model_copy(update=dict(y=old))
            assert check.measure(frame, i, 0, plate, previous)["edges"] == [new, new+80]
            # Restore only the old exposed strip. This must not be forgiven as chroma bleed.
            bad = frame.copy()
            bad.paste(check.card, (layer.x, old))
            bad.paste(check.card, (layer.x, new))
            with pytest.raises(StudioError) as err:
                check.measure(bad, i, 0, plate, previous)
            assert err.value.code in {"CARD_POSITION", "OLD_CARD_REMAINS"}


def test_old_measurement_flags_are_not_the_result(delivery, monkeypatch):
    """A stale success file must not cause verify to skip the actual decode."""
    calls = []
    original = Media.frame_hashes

    def tamper_decode(self, path, length):
        calls.append(path)
        values = original(self, path, length)
        if path.name == "final.mp4" and path.parent.name == "r0002":
            values[0] = "0"*64
        return values

    monkeypatch.setattr(Media, "frame_hashes", tamper_decode)
    sdk = Studio.open(delivery)
    assert json.loads((delivery/sdk.inspect()["artifacts"]["verification"]).read_text("utf-8"))["passed"]
    with pytest.raises(StudioError) as error:
        sdk.verify("r0002")
    assert calls and error.value.code == "CLIP_MISMATCH" and error.value.details["frame"] == 0
