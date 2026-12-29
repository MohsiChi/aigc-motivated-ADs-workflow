"""The handoff contract. Every CLI invocation starts with no in-memory project state."""
import hashlib
import json
import subprocess
import sys

import pytest


def cli(*args, code=0):
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "app.studio", *map(str, args)],
        capture_output=True, timeout=480,
    )
    assert proc.returncode == code, (proc.stdout.decode(), proc.stderr.decode())
    result = json.loads(proc.stdout.decode("utf-8"))
    assert result["schema_version"] == 1
    if code:
        assert {"code", "message", "retryable", "details"} <= result.keys()
    return result


def snapshot(root):
    return {p.relative_to(root).as_posix(): (p.stat().st_mtime_ns,
                                           hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


@pytest.mark.media
def test_caption_revision_from_a_fresh_process(tmp_path):
    root = tmp_path / "交接 样片"
    root.mkdir()
    assert cli("doctor")["status"] == "ready"
    demo = cli("demo", "--root", root)
    assert demo["revision"] == "r0001"
    before = snapshot(root)
    assert cli("demo", "--root", root, code=3)["code"] == "NOT_EMPTY"
    state = cli("inspect", "--root", root)
    assert state["head"] == "r0001"
    assert [s["frames"] for s in state["scenes"]] == [[0, 75], [75, 275], [275, 375]]
    args = ["--root", root, "--request", "requests/raise-caption.json"]
    strict = cli("plan", *args[:-1], "requests/strict.json", code=3)
    assert strict["code"] == "PROTECTED_OVERLAP"
    plan = cli("plan", *args)
    assert plan == cli("plan", *args)
    assert plan["status"] == "ready"
    assert (plan["old_y"], plan["requested_y"], plan["applied_y"]) == (960, 560, 654)
    assert plan["affected_frames"] == [75, 275]
    assert plan["findings"][0]["observed"]["overlap_px2"] == 8400
    assert plan["legal_y"] == [[64, 446], [654, 1080]]
    assert plan["external_cost_usd"] == 0
    assert snapshot(root) == before

    publish = ["apply", *args, "--expect-plan", plan["plan_id"]]
    result = cli(*publish)
    assert not result["replayed"] and result["revision"] == "r0002"
    assert result["counts"]["encoded_frames"] == 200
    assert result["counts"]["reused_clips"] == 2
    assert result["counts"]["plate_frames"] == 0
    assert (root / result["review"]).is_file()
    after = snapshot(root)
    assert all(after[name] == data for name, data in before.items() if name != "HEAD")
    report = cli("verify", "--root", root, "--revision", "r0002")
    assert report["passed"]
    assert report["media"]["frames"] == 375
    assert report["media"]["timestamps_checked"] == 375
    assert report["comparison"]["unchanged_frames"] == 175
    assert report["comparison"]["changed_frames"] == 200
    assert report["comparison"]["outside_changed_pixels"] == 0
    assert report["visual"]["frames_checked"] == 200
    assert report["visual"]["measured_edges"] == [[654, 734]]
    assert report == json.loads((root / result["verification"]).read_text("utf-8"))
    assert len(report["evidence_images"]) == 22
    assert {r["frame"] for r in report["evidence_images"]} == {74, 75, 175, 274, 275}
    assert report["findings"][0]["status"] == "resolved"
    assert cli("verify", "--root", root, "--revision", "r0001")["passed"]
    assert cli(*publish)["replayed"]
    assert cli(*publish[:-1], "0" * 64, code=3)["code"] == "STALE_PLAN"
    assert snapshot(root) == after
