"""End-to-end controls against disposable copies of the full-sized M2 examples."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.studio import Studio, StudioError
from app.studio.examples.landmarks import glyph
from app.studio.examples.rig_injections import damage
from app.studio.media import Media
from app.studio.project import sha, write_json
from app.studio.timeline import render, rigid
from app.studio.timeline.artwork import place
from app.studio.timeline.schema import Canvas

PROJECTS = {"orbit": 200, "soli": 250}


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def inject(project, sdk, sample, logs):
    head = sha(project/"HEAD")
    plan = (sdk.propose_repair(18, "rotor", amplitude_px=26, scope="shared") if sample == "orbit" else
            sdk.propose_repair(120, "caption", requested_y=1024))
    paint = render.paint

    def failed(frame):
        if sample == "orbit" and frame.index == 18:
            item = frame.placements[0]
            changed, _, _ = damage(glyph(0), dict(kind="wave", amplitude=8), frame.index, False)
            item.image = place(changed, item.pose)
        im = paint(frame)
        if sample == "soli" and frame.index == 68:
            # This fill passes a naive color-only detector.
            im.paste((255, 237, 170), (120, 217, 620, 371))
        return im

    try:
        with patch.object(render, "paint", failed):
            sdk.apply(plan["request"], expect_plan=plan["plan_id"])
    except StudioError as exc:
        issue = exc.details["finding"]
        expected = ("RIG_DEFORMED", [18, 19]) if sample == "orbit" else ("RELAY_JUMP", [68, 69])
        check((exc.code, issue["frames"]) == expected, exc.as_dict())
        check(sha(project/"HEAD") == head and sdk.inspect()["head"] == "r0002", "failed edit moved HEAD")
        check(not (project/"revisions/r0003").exists(), "published a broken version")
        if sample == "orbit":
            check(len(issue["review_references"]) == 2, "shared reference lost")
        folder = logs/sample
        folder.mkdir()
        shutil.copyfile(project/issue["image"], folder/"failure.png")
        check(sha(folder/"failure.png") == issue["image_sha256"], "wrong failure screenshot")
        save = exc.as_dict()
        save.update(verified_head="r0002", head_sha256=head, isolated_copy=True, failed_frame="failure.png")
        write_json(folder/"blocker.json", save)
        return dict(project=sample, code=exc.code, frames=issue["frames"], head_unchanged=True,
                    evidence=sample+"/blocker.json")
    raise RuntimeError("corruption not detected")


def restore(project, sdk, sample, logs):
    paths = [project/"revisions"/rev/filename for rev in ("r0001", "r0002")
             for filename in ("final.mp4", "receipt.json")]
    before = [sha(p) for p in paths]
    plan = sdk.plan_restore("r0001")
    check(plan["status"] == "ready" and not plan["estimated_encoded_frames"], "restore requested encoding")
    result = sdk.restore("r0001", expect_plan=plan["plan_id"])
    check(result["revision"] == "r0003" and result["parent"] == "r0002", "incorrect restore revision")
    actual = sha(project/result["video"])
    check(before[0] == actual and before == [sha(p) for p in paths], "restored file or history mismatch")
    new = Studio.open(project)
    report = new.verify("r0003")
    check(report["passed"] and report["comparison"]["source_revision"] == "r0001", "restore failed")
    counts = result["counts"]
    check(counts["reused_frames"] == PROJECTS[sample] and not counts["encoded_frames"]
          and not counts["mux_calls"] and not report["comparison"]["reused_differences"], "unexpected work")
    head = sha(project/"HEAD")
    replay = new.restore("r0001", expect_plan=plan["plan_id"])
    check(replay["replayed"] and not any(replay["invocation_counts"].values()) and sha(project/"HEAD") == head,
          "restore replay performed work")
    state = new.inspect()
    check(state["revisions"] == ["r0003", "r0002", "r0001"] and state["review"]["state"] == "verified",
          "wrong history or stale review")
    folder = logs/sample
    folder.mkdir()
    for name, data in (("plan", plan), ("receipt", result), ("verification", report), ("replay", replay)):
        write_json(folder/f"{name}.json", data)
    return dict(project=sample, isolated_copy=True, history=state["revisions"], verified=report["passed"],
                counts=counts, reused_differences=report["comparison"]["reused_differences"],
                r0001_sha256=before[0], r0003_sha256=actual, history_unchanged=True, replayed=True)


def controls(out, name, operation):
    logs = out/"evidence"/name
    logs.mkdir(exist_ok=False)
    results = []
    for sample, frames in PROJECTS.items():
        source = out/sample
        head = sha(source/"HEAD")
        with tempfile.TemporaryDirectory(prefix="studio-m2-control-") as temp:
            project = Path(temp)/sample
            shutil.copytree(source, project)
            sdk = Studio.open(project)
            info = sdk.inspect()
            check(info["total_frames"] == frames and info["head"] == "r0002", "expected the two demo revisions")
            result = operation(project, sdk, sample, logs)
            check(sha(source/"HEAD") == head, "unexpected edit to the source project")
            results.append(result)
            print(name, sample, "passed", flush=True)
    write_json(logs/"summary.json", dict(schema_version=1, tests=results))


def check_markers(out):
    """Re-measure core-to-ring contrast from the actual MP4s, even for early timeline/2 receipts."""
    tools = Media.discover()
    samples = []
    for sample in PROJECTS:
        for rev in ("r0001", "r0002"):
            folder = out/sample/"revisions"/rev
            report = json.loads((folder/"verification.json").read_text("utf8"))
            spec = Canvas.model_validate(report["specification"])
            for t in report["transitions"]:
                a, b = t["frames"]
                with closing(render.read_frames(tools, folder/"final.mp4", spec, a, b-a)) as stream:
                    measurements = [rigid.marker_contrast(im, point)
                                    for im, point in zip(stream, t["centers"], strict=True)]
                check(len(measurements) == b-a and min(measurements) >= rigid.MIN_LIGHT_CONTRAST,
                      "missing light in a verified video")
                samples.append(dict(project=sample, revision=rev, transition=t["id"], frames=[a, b],
                                    min_contrast=min(measurements), worst_frame=a+measurements.index(min(measurements)),
                                    contrast=measurements))
    check(sum(len(e["contrast"]) for e in samples) == 78, "unexpected transition coverage")
    write_json(out/"evidence/marker-contrast.json", dict(schema_version=1, passed=True,
               min_required=rigid.MIN_LIGHT_CONTRAST, observations=samples))
    print("markers", len(samples), "passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="generated M2 acceptance folder")
    parser.add_argument("--check", choices=("faults", "restore", "markers", "all"), default="all")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.check in ("markers", "all"):
        check_markers(out)
    if args.check in ("faults", "all"):
        controls(out, "faults", inject)
    if args.check in ("restore", "all"):
        controls(out, "restore", restore)


if __name__ == "__main__":
    main()
