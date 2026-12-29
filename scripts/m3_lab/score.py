"""Join immutable predictions to private event labels only after an inspection completes."""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from app.studio.project import read_json, sha, write_json


def score(labels, decisions):
    counts = Counter()
    for ident, label in labels.items():
        status = decisions[ident]["status"]
        faulty = label["faulty"]
        cells = {"flag": "tp" if faulty else "fp", "pass": "fn" if faulty else "tn",
                 "unknown": "unknown_fault" if faulty else "unknown_clean"}
        counts[cells[status]] += 1
    n, hits = len(labels), counts["tp"]
    unknown = counts["unknown_fault"]+counts["unknown_clean"]
    actual = sum(1 for r in labels.values() if r["faulty"])
    predicted = hits+counts["fp"]
    return dict(n=n, positives=actual, tp=hits, fp=counts["fp"], fn=counts["fn"], tn=counts["tn"],
                unknown=unknown, unknown_fault=counts["unknown_fault"], unknown_clean=counts["unknown_clean"],
                precision=hits/predicted if predicted else None,
                recall=hits/actual if actual else None, unknown_rate=unknown/n if n else None)


def join(truth, results, output):
    labels = read_json(truth)["events"]
    record = read_json(results)
    report = {k: record[k] for k in ("schema_version", "source", "frames", "cold_s",
                                     "model_sha256", "common_decode_load_s")}
    report.update(decisions_sha256=sha(results), truth_sha256=sha(truth))
    previous, elapsed = set(), 0
    for name in ("rules", "pixels", "ocr"):
        if name not in record["methods"]:
            continue
        method = record["methods"][name]
        outcomes = method["outcomes"]
        if set(outcomes) != set(labels):
            raise ValueError("Mismatched event identifiers")
        correct = {i for i, d in outcomes.items() if labels[i]["faulty"] and d["status"] == "flag"}
        groups = {}
        for cat in sorted({v["category"] for v in labels.values()}):
            one = {i: v for i, v in labels.items() if v["category"] == cat}
            groups[cat] = score(one, outcomes)
        totals = score(labels, outcomes)
        report[name] = dict(**totals, by_category=groups, measured_s=method["seconds"],
                            added_s=method["seconds"]-elapsed, added_tp=len(correct-previous),
                            lost_tp=len(previous-correct), ocr_calls=method["ocr_calls"],
                            provider_calls=method["provider_calls"], external_usd=method["usd"])
        print(name, totals, round(method["seconds"], 4))
        previous, elapsed = correct, method["seconds"]
    write_json(output, report)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--truth", type=Path, required=True)
    cli.add_argument("--decisions", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    p = cli.parse_args()
    join(p.truth, p.decisions, p.output)
