"""Reconcile recorded trials to their original files before publishing the comparison."""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from app.studio.campaign.drawing import VARIANTS
from app.studio.project import check_file, local, read_json, sha, write_json
from .trial import GROUPS, METRICS, ORDERS


def confirm_row(row, arm):
    """Check every submitted file and metric, including intermediate versions."""
    folder = local(arm, row["folder"])
    raw = read_json(local(arm, row["raw_record"]), external=True)
    if any(raw[k] != row[k] for k in METRICS):
        raise ValueError(f"Metric mismatch in {row['raw_record']}")
    result = {}
    for variant in VARIANTS:
        pair = row["movies"][variant]
        for filename, field in ((f"videos/{variant}.mp4", "mp4_sha256"),
                                (f"covers/{variant}.png", "cover_sha256")):
            check_file(folder, filename, pair[field])
            result[filename] = pair[field]
    return result


def timeline(record):
    """Elapsed is cumulative across approval, retry and acceptance. Never add it twice."""
    assigned = datetime.fromisoformat(record["started"])
    n = 0
    for event in record["log"]:
        end = datetime.fromisoformat(event["complete"])
        received = datetime.fromisoformat(event["received"])
        if abs((end-assigned).total_seconds()-event["elapsed_s"]) > .1:
            raise ValueError("Timing discontinuity")
        if abs((end-received).total_seconds()-event["judge_s"]) > .1:
            raise ValueError("Independent check duration mismatch")
        if event["result"]["status"] == "accepted":
            assigned = end
            n += 1
    if n != record["index"]:
        raise ValueError("Missing acceptance in clock records")
    return assigned


def reconcile(lab, report, output):
    prepared, recorded, teams = {}, 0, {}
    for product in ORDERS:
        kit = lab/"inputs"/product
        reference = lab/"reference"/product/"reference.json"
        truth = lab/"truth"/product/"events.json"
        baseline = read_json(reference)
        injections = read_json(truth)
        for name, signature in read_json(check_file(kit, "fingerprints.json", baseline["source"]))["files"].items():
            check_file(kit, name, signature)
        for variant in VARIANTS:
            check_file(lab/"injections"/product, variant+".mp4", injections["events"][variant]["sha256"])
        shutil.copyfile(reference, output/(product+"-reference.json"))
        prepared[product] = dict(prepare_s=baseline["total_s"], inject_s=injections["elapsed"],
                                 reference_sha256=sha(reference), truth_sha256=sha(truth))
    prior = None
    for side in report["arm_order"]:
        log = read_json(lab/"records"/side/"timing.json")
        if prior and datetime.fromisoformat(log["started"]) < prior:
            raise ValueError("Overlapping arms")
        prior = timeline(log)
        count = 0
        for row in report["groups"][side]["rows"]:
            count += len(confirm_row(row, lab/"arms"/side))
            if row["stage"] != "effect":
                continue
            truth = read_json(lab/"truth"/row["product"]/"events.json")["events"]
            approval = [event["result"] for event in log["log"] if event["number"] == row["number"]
                        and event["result"]["status"] == "approved"]
            if len(approval) != 1 or {v["variant"]: v["frames"] for v in approval[0]["findings"]} != {
                    v: event["interval"] for v, event in truth.items()}:
                raise ValueError("Fault assessment does not match the withheld intervals")
        teams[side] = dict(rows=log["index"], submitted_files=count, started=log["started"],
                           finished=prior.isoformat(), log_sha256=sha(lab/"records"/side/"timing.json"))
        recorded += count
    if set(teams) != set(GROUPS):
        raise ValueError("Missing trial arm")
    write_json(output/"trace.json", dict(schema_version=1, preparation=prepared, groups=teams,
                                        recorded_file_positions=recorded, all_hashes_match=True))


def preserve(lab, source, output):
    """Archive the exact registered edition next to the final team's scripts."""
    scripts = output/"programs"
    scripts.mkdir()
    signatures = read_json(lab/"registration.json")["provenance"]
    # Keep HTML source templates out of the playable pages in the release.
    paths = {"LICENSE": Path("LICENSE")}
    for name, checksum in signatures.items():
        relative = Path(name.replace("\\", "/")).as_posix()
        paths["registered/"+relative] = check_file(source, relative, checksum)
    for side in GROUPS:
        for path in sorted((lab/"arms"/side).glob("*.py")):
            paths[side+"/"+path.name] = path
    archive = scripts/"timed.zip"
    with ZipFile(archive, "x", compression=ZIP_DEFLATED) as target:
        for name, file in paths.items():
            target.write(file, name)
    with ZipFile(archive) as bundle:
        if bundle.testzip() or sorted(bundle.namelist()) != sorted(paths):
            raise ValueError("Registered files were not preserved")
    write_json(scripts/"index.json", dict(schema_version=1, registered_files=len(signatures),
               archive=archive.name, sha256=sha(archive), files={key: sha(path) for key, path in paths.items()}))
