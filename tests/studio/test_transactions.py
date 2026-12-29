"""One writer, optimistic plans, replay, failed and interrupted publication."""
import json
import os
import subprocess
import sys

import pytest

from app.studio import Studio, StudioError
from app.studio import project as storage
from app.studio.media import Media
from app.studio.project import Repository, sha

pytestmark = pytest.mark.media


def plan_for(root):
    sdk = Studio.open(root)
    request = sdk.request("requests/raise-caption.json")
    return sdk, request, sdk.plan(request)["plan_id"]


def files(root):
    return {p.relative_to(root): (sha(p), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


def never(*a, **kw):
    pytest.fail("a read-only, rejected or replayed operation reached the encoder")


def test_rejections_have_no_effect(project, monkeypatch):
    sdk, req, reviewed = plan_for(project)
    before = files(project)
    monkeypatch.setattr(Media, "encode", never)
    monkeypatch.setattr(Media, "join", never)
    changes = [
        (dict(resolution="reject"), "PROTECTED_OVERLAP"), (dict(scene_id="s03"), "SCENE_LOCKED"),
        (dict(layer_id="cup_mark"), "LAYER_LOCKED"), (dict(expected_y=20), "OLD_VALUE_MISMATCH"),
        (dict(requested_y=1081), "OUT_OF_BOUNDS"), (dict(other="extra"), "INVALID_REQUEST"),
        (dict(requested_y=657), "STALE_PLAN"), (dict(base_revision="r9999"), "STALE_PLAN"),
    ]
    for change, code in changes:
        request = {**req.model_dump(), **change}
        with pytest.raises(StudioError) as raised:
            sdk.apply(request, expect_plan=reviewed)
        assert raised.value.code == code
    assert sdk.plan(req)["plan_id"] == reviewed
    with pytest.raises(StudioError) as raised:
        sdk.apply(req, expect_plan="0"*64)
    assert raised.value.code == "STALE_PLAN"
    assert files(project) == before


def test_noop_avoids_revision_and_encoding(project, monkeypatch):
    sdk, req, _ = plan_for(project)
    same = req.model_copy(update={"requested_y": req.expected_y})
    before = files(project)
    monkeypatch.setattr(Media, "encode", never)
    plan = sdk.plan(same)
    result = sdk.apply(same, expect_plan=plan["plan_id"])
    assert result["status"] == "unchanged" and result["revision"] == "r0001"
    assert result["counts"]["encoded_frames"] == 0
    assert files(project) == before


def test_old_request_replay_after_another_edit_never_moves_head(delivery, monkeypatch):
    sdk = Studio.open(delivery)
    first = json.loads((delivery/"revisions/r0002/plan.json").read_text("utf8"))
    new = dict(first["request"], base_revision="r0002", expected_y=654, requested_y=670)
    plan = sdk.plan(new)
    result = sdk.apply(new, expect_plan=plan["plan_id"])
    assert result["revision"] == "r0003" and result["counts"]["encode_calls"] == 1
    assert sdk.verify("r0003")["comparison"]["outside_changed_pixels"] == 0
    before = files(delivery)
    monkeypatch.setattr(Media, "encode", never)
    replayed = sdk.apply(first["request"], expect_plan=first["plan_id"])
    assert replayed["revision"] == "r0002" and replayed["replayed"]
    assert all(v == 0 for v in replayed["invocation_counts"].values())
    assert sdk.inspect()["head"] == "r0003"
    for wrong in (first["plan_id"], "0"*64):
        with pytest.raises(StudioError) as error:
            sdk.apply(dict(first["request"], requested_y=712), expect_plan=wrong)
        assert error.value.code == "STALE_PLAN"
    assert files(delivery) == before


def test_two_processes_cannot_publish_divergent_edits(project):
    sdk, req, reviewed = plan_for(project)
    other = dict(req.model_dump(), requested_y=690)
    (project/"second.json").write_text(json.dumps(other), encoding="utf8")
    commands = [("requests/raise-caption.json", reviewed), ("second.json", sdk.plan(other)["plan_id"])]
    procs = [subprocess.Popen([sys.executable, "-m", "app.studio", "apply", "--root", project,
                               "--request", name, "--expect-plan", plan_id],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
             for name, plan_id in commands]
    results = [json.loads(p.communicate(timeout=180)[0]) for p in procs]
    assert sorted(p.returncode for p in procs) == [0, 3], results
    assert {r.get("revision") for r in results} == {None, "r0002"}
    assert any(r.get("code") in ("WRITER_BUSY", "STALE_PLAN") for r in results)
    assert sdk.inspect()["revisions"] == ["r0002", "r0001"]


def test_damaged_cache_cannot_trigger_unauthorized_regeneration(project, monkeypatch):
    sdk, req, reviewed = plan_for(project)
    clip = project/sdk.inspect()["scenes"][0]["clip"]
    clip.write_bytes(b"broken")
    monkeypatch.setattr(Media, "encode", never)
    for action in (lambda: sdk.plan(req), lambda: sdk.apply(req, expect_plan=reviewed)):
        with pytest.raises(StudioError) as error:
            action()
        assert error.value.code == "INTEGRITY_ERROR" and error.value.details["file"].endswith("/clip.mp4")
    assert Repository(project).head().revision == "r0001"


@pytest.mark.parametrize("failure", ["disk_full", "timeout", "denied_head"])
def test_failed_attempt_keeps_previous_video_and_receipt(project, monkeypatch, failure):
    sdk, req, reviewed = plan_for(project)
    head = (project/"HEAD").read_bytes()
    orig_video = sha(project/"revisions/r0001/final.mp4")

    def interrupt(*args, **kwargs):
        if failure == "timeout":
            raise StudioError("TIMEOUT", "test renderer stalled", exit_code=4, retryable=True)
        raise OSError(28, "simulated disk failure")

    if failure == "denied_head":
        monkeypatch.setattr(Repository, "_replace_head", interrupt)
    elif failure == "disk_full":
        import app.studio.service as service
        monkeypatch.setattr(service, "write_json", interrupt)
    else:
        monkeypatch.setattr(Media, "join", interrupt)
    with pytest.raises(StudioError) as error:
        sdk.apply(req, expect_plan=reviewed)
    assert error.value.code == ("TIMEOUT" if failure == "timeout" else "IO_ERROR")
    assert list(project.glob("runs/*/failure.json"))
    assert (project/"HEAD").read_bytes() == head
    assert sha(project/"revisions/r0001/final.mp4") == orig_video
    assert sdk.inspect()["head"] == "r0001"
    assert sdk.verify("r0001")["passed"]


def test_hard_exit_between_directory_and_head_is_recoverable(project):
    sdk, req, reviewed = plan_for(project)
    old_head = (project/"HEAD").read_bytes()
    script = """
import os, sys
from app.studio import Studio
from app.studio.project import Repository
Repository._replace_head = lambda *args: os._exit(73)
sdk = Studio.open(sys.argv[1])
sdk.apply(sdk.request("requests/raise-caption.json"), expect_plan=sys.argv[2])
"""
    run = subprocess.run([sys.executable, "-c", script, project, reviewed], capture_output=True, timeout=180)
    assert run.returncode == 73, run.stderr
    assert (project/"HEAD").read_bytes() == old_head
    pending = sdk.inspect()["pending"]
    assert pending["orphan_revisions"] == ["r0002"]
    assert len(pending["interrupted_runs"]) == 1
    with pytest.raises(StudioError) as raised:
        sdk.verify("r0002")
    assert raised.value.code == "UNCOMMITTED_REVISION"
    assert sdk.verify("r0001")["passed"]
    fresh = sdk.apply(req, expect_plan=reviewed)
    assert fresh["revision"] == "r0002" and not fresh["replayed"]
    assert list(project.glob("runs/*/uncommitted/receipt.json"))
    assert not sdk.inspect()["pending"]["orphan_revisions"]
    assert sdk.verify("r0002")["passed"]


def test_output_link_cannot_redirect_a_build(project, tmp_path):
    sdk, req, reviewed = plan_for(project)
    outside = tmp_path / "outside"
    outside.mkdir()
    runs = project / "runs"
    runs.rename(project / "original-runs")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(outside), str(runs))
    else:
        runs.symlink_to(outside, target_is_directory=True)
    with pytest.raises(StudioError) as rejected:
        sdk.apply(req, expect_plan=reviewed)
    assert rejected.value.code == "UNSAFE_PATH"
    assert not list(outside.iterdir())
    assert storage.read_json(project/"HEAD")["revision"] == "r0001"
