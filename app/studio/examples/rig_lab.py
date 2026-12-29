"""Reproducible, held-out, real H.264 event evaluation with a separate label stream."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ..media import Media
from ..models import Spec, require
from ..project import sha, write_json
from ..timeline import rigid
from ..timeline.artwork import place
from ..timeline.schema import Rig
from ..timeline.timing import Pose
from .rig_injections import damage, schedule, test_object

SPEC = Spec(width=640, height=400, fps=[25, 1])
N = 110


def flight(i, holdout):
    t = i/(N-1)
    theta = t*math.tau
    if holdout:
        return Pose(421-202*t, 200+12*math.sin(theta), math.radians(22-31*t), .94+.07*math.cos(theta))
    return Pose(208+217*t, 200+17*math.sin(theta), math.radians(-19+34*t), .9+.14*t)


def ground(i, holdout):
    bg = Image.new("RGB", SPEC.size, "#160f2f" if holdout else "#091d30")
    d = ImageDraw.Draw(bg)
    line = "#2a2548" if holdout else "#122f44"
    for j in range(-32, 656, 32):
        x = j+i//4
        d.line((x, 0, x, 399), fill=line)
    for y in range(0, 400, 32):
        d.line((0, y, 639, y), fill=line)
    d.text((18, 14), "RIG   /   B" if holdout else "RIG   /   A", fill="#9bb4c1", font=ImageFont.load_default(size=15))
    d.text((570, 362), f"F {i:03d}", fill="#9bb4c1", font=ImageFont.load_default(size=15))
    return bg


def place_on(bg, image, transform, dx=0, dy=0):
    raster = place(image, transform)
    x, y = transform.bounds(image.size)[:2]
    bg.paste(raster, (x+dx,y+dy), raster)
    return bg


def generated(holdout, events):
    original, _ = test_object(holdout)
    for i in range(N):
        ev = next((e for e in events if e["frames"][0] <= i < e["frames"][1]), None)
        obj, x, y = damage(original, ev, i, holdout) if ev else (original, 0, 0)
        yield place_on(ground(i, holdout), obj, flight(i, holdout), x, y)


def _classify(row):
    """Classify the first-order failure. Geometric displacement may also uncover an edge."""
    if "RIG_LOST" in row["issues"]:
        return "lost"
    if "RIG_DEFORMED" in row["issues"]:
        n = row["anchor_count"]
        q, p = row["target"][:n], row["observed"][:n]
        ratios = [math.dist(p[j], p[k])/math.dist(q[j], q[k]) for j in range(n) for k in range(j)]
        # A global anisotropic change distorts anchor distances in different directions.
        return "squeeze" if max(ratios)-min(ratios) >= .03 else "wave"
    if "MOTION_DRIFT" in row["issues"]:
        return "jitter"
    if "RIG_TRANSFORM_DRIFT" in row["issues"]:
        return "transform"
    if "EDGE_LOSS" in row["issues"]:
        return "edge"
    return None


def analyze(tools, path, holdout):
    image, config = test_object(holdout)
    rig = Rig(**config)
    measured, events = [], []
    probe = tools.probe(path, SPEC, N)
    for i, actual in enumerate(tools.rgb(path, SPEC)):
        pose = flight(i, holdout)
        base = ground(i, holdout)
        expected = place_on(base.copy(), image, pose)
        row = rigid.measure(actual, rig, pose, image.size, expected=expected, clean=base)
        kind = _classify(row)
        if kind:
            if events and events[-1]["category"] == kind and events[-1]["frames"][1] == i:
                events[-1]["frames"][1] = i+1
            else:
                events.append(dict(category=kind, frames=[i, i+1]))
        measured.append((i, row))
    return dict(schema_version=1, thresholds=rigid.LANDMARKS, media=probe, file=path.name,
                sha256=sha(path), events=events, metrics=rigid.summary(measured, SPEC.fps), observations=measured)


def score(truth, report):
    matches = []
    for ev in truth:
        category = ev["kind"]
        hit = dict(category=category, frames=ev["frames"]) in report["events"]
        start, end = ev["frames"]
        metrics = rigid.summary(report["observations"][start:end], SPEC.fps)
        matches.append(dict(kind=ev["kind"], detected=hit, frames=ev["frames"], metrics=metrics))
    tp = sum(int(entry["detected"]) for entry in matches)
    return dict(events=matches, detected=tp, misses=len(truth)-tp,
                false_positives=len(report["events"])-tp, unknown=report["metrics"]["unknown"])


def gallery(tools, root, summary):
    from ..timeline.preview import still

    sheet = Image.new("RGB", (1100, 4*322+24), "#0c1822")
    d = ImageDraw.Draw(sheet)
    for k, event in enumerate(summary["events"]):
        start, end = event["frames"]
        i = start+(end-start)//2
        y = k*322+12
        d.text((18, y), f"{event['kind'].upper()}    /    F {i:03d}       CONTROL     +     INJECTION",
               font=ImageFont.load_default(size=17), fill="#d9edcf")
        for j, name in enumerate(["clean", "faults"]):
            img = still(tools, root/(name+".mp4"), SPEC, i)
            cx = round(flight(i, True).x)
            view = img.crop((cx-192, 25, cx+192, 375)).resize((308, 281), Image.Resampling.LANCZOS)
            sheet.paste(view, (17+j*318, y+29))
        m = event["metrics"]
        for q, text in enumerate([f"Frames       [{start}, {end})",
                                   f"Peak         {m['max_px']} px",
                                   f"Shape        {m['shape_max_px']} px",
                                   f"Motion       {m['motion_max_px']} px",
                                   f"Edge min     {m['min_edge_retained']}",
                                   f"Duration     {m['duration_frames']} f"]):
            d.text((704, y+54+q*37), text, font=ImageFont.load_default(size=21), fill="#a8e6d2")
    sheet.save(root/"evidence.png")

def build(folder):
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=False)
    tools = Media.discover()
    reports = {}
    for name, other in (("calibration", False), ("evaluation", True)):
        base = root/name
        base.mkdir()
        truth = schedule(other)
        write_json(base/"truth.json", dict(schema_version=1, events=truth))
        for key, events in (("clean", []), ("faults", truth)):
            path = base/(key+".mp4")
            tools.encode(path, generated(other, events), SPEC)
            report = analyze(tools, path, other)
            write_json(base/(key+".json"), report)
            scorecard = score(events, report)
            reports[name+"/"+key] = dict(score=scorecard, metrics=report["metrics"], artifact=report["sha256"])
            if key=="faults" and other:
                gallery(tools, base, scorecard)
    passed = all(not any(row["score"][k] for k in ("misses", "false_positives", "unknown"))
                 for row in reports.values())
    total = dict(schema_version=1, passed=passed, tools=tools.versions, results=reports,
                 anchor_scale_spread_threshold=.03, criterion="exact class and exact [first, end) event interval")
    write_json(root/"results.json", total)
    require(passed, "注入检测有漏报、误报或未判定", code="EXPERIMENT_FAILED", file=str(root/"results.json"))
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    print(json.dumps(build(parser.parse_args().out), ensure_ascii=False))
