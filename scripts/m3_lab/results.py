"""Aggregate recorded operator sessions, never dry-run estimates or generated timings."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from statistics import median

from app.studio.project import read_json, sha, write_json
from .trial import GROUPS, METRICS, SCHEDULE


def rows_for(lab, team):
    record = read_json(lab/"records"/team/"timing.json")
    if record["index"] != len(SCHEDULE):
        raise ValueError(f"{team} has not completed the sequence")
    rows = []
    for n, (item, phase) in enumerate(SCHEDULE, 1):
        events = [e for e in record["log"] if e["number"] == n]
        attempts = [e for e in events if e["action"] == "submit"]
        last = attempts[-1]
        result = last["result"]
        assert last["item"] == item and last["phase"] == phase and result["status"] == "accepted"
        timings = sum(e["judge_s"] for e in events)
        first = attempts[0]["result"]
        row = dict(team=team, number=n, product=item, stage=phase, elapsed_s=last["elapsed_s"],
                   desk_s=timings, operator_s=last["elapsed_s"]-timings,
                   attempts=len(attempts), approval_attempts=len(events)-len(attempts),
                   rejections=sum(e["result"]["status"] == "rejected" for e in events),
                   budget_s=last["budget_s"], within_budget=last["within_budget"],
                   first_pass=first.get("accepted", 0), accepted=result["accepted"],
                   decoded=result["decoded"], protected=result["protected"], outside=result["outside"],
                   movies=result["movies"], folder=last["folder"], raw_record=last["record"],
                   **last["metrics"])
        rows.append(row)
    return rows


def aggregate(rows):
    if not rows:
        raise ValueError("Empty group")
    summed = ("elapsed_s", "desk_s", "operator_s", "rejections", "attempts", "approval_attempts",
              "first_pass", "accepted", "decoded", "protected", "outside", *METRICS)
    return dict(rounds=len(rows), planned=len(rows)*6, median_s=median(r["elapsed_s"] for r in rows),
                median_operator_s=median(r["operator_s"] for r in rows),
                in_budget=sum(1 for r in rows if r["within_budget"]),
                **{k: sum(r[k] for r in rows) for k in summed})


def summary(lab):
    registration = read_json(lab/"registration.json")
    report = dict(schema_version=1, arm_order=registration["arm_order"], registration=sha(lab/"registration.json"),
                  primary=registration["primary"], groups={})
    for team in GROUPS:
        rows = rows_for(lab, team)
        feedback = [r for r in rows if r["stage"] != "cold"]
        report["groups"][team] = dict(
            cold=aggregate([r for r in rows if r["stage"] == "cold"]),
            feedback=aggregate(feedback), pilot=aggregate(feedback[:4]), repeat=aggregate(feedback[4:]),
            stages={k: aggregate([r for r in rows if r["stage"] == k]) for k in
                    ("local", "price", "effect", "delivery")}, all=aggregate(rows), rows=rows,
            log_sha256=sha(lab/"records"/team/"timing.json"))
    direct, studio = [report["groups"][name] for name in GROUPS]
    report["comparison"] = {}
    for subset in ("feedback", "cold", "pilot", "repeat"):
        a, b = direct[subset], studio[subset]
        report["comparison"][subset] = dict(
            wall_median_saving=1-b["median_s"]/a["median_s"],
            wall_total_saving=1-b["elapsed_s"]/a["elapsed_s"],
            operator_median_saving=1-b["median_operator_s"]/a["median_operator_s"])
    report["comparison"]["time_target"] = report["comparison"]["feedback"]["wall_median_saving"] >= .30
    return report


def save(report, path):
    path.mkdir(parents=True, exist_ok=True)
    write_json(path/"comparison.json", report)
    rows = [{k: v for k, v in r.items() if k != "movies"} for team in GROUPS
            for r in report["groups"][team]["rows"]]
    with (path/"rounds.csv").open("x", newline="", encoding="utf-8-sig") as dest:
        writer = csv.DictWriter(dest, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = summary(args.root)
    save(report, args.out)
    print(json.dumps(report["comparison"], indent=2))
