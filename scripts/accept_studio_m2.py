"""Rebuild both M2 examples through the public CLI, with fresh processes and offline inputs.

Run from the repository root with the project interpreter. Never changes an existing delivery.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def snapshot(folder):
    def identify(p):
        h = hashlib.sha256()
        with p.open("rb") as f:
            while block := f.read(1024*1024):
                h.update(block)
        return h.hexdigest(), p.stat().st_size, p.stat().st_mtime_ns
    return {p.relative_to(folder).as_posix():identify(p) for p in folder.rglob("*") if p.is_file()}


def run(module, *args, status=0):
    env = dict(os.environ, PYTHON_DOTENV_DISABLED="1", MOCK_LLM="1", GEN_PROVIDER="mock")
    proc = subprocess.run([sys.executable, "-X", "utf8", "-m", module, *map(str,args)],
                          capture_output=True, timeout=1200, env=env)
    if proc.returncode != status:
        raise RuntimeError((proc.stdout+proc.stderr).decode("utf8","replace")[-2000:])
    if module == "app.studio":
        check(len(proc.stdout.splitlines())==1, "expected one JSON object")
        return json.loads(proc.stdout)


def locate_feedback(info, parameter):
    """An independent caller can find the editable target from inspect alone."""
    review = info["review"]
    check(review["state"] == "changes_requested", "missing handoff")
    decision = review["active"][-1]["decision"]
    frame = decision["frames"][0]
    segment, = (p for p in info["segments"] if p["frames"][0] <= frame < p["frames"][1])
    active, = (s for s in segment["inputs"] if s["foreground"][0] <= frame < s["foreground"][1])
    shot, = (s for s in info["scenes"] if s["id"] == active["scene_id"])
    local = frame - shot["frames"][0]
    editable = {f["id"] for f in info["effects"] if f["editable"]}
    options = [layer["id"] for layer in shot["layers"]
               if layer["start"] <= local < (layer["end"] or shot["length"]) and not shot["locked"]
               and (layer["editable_y"] if parameter == "--y" else layer["effect"] in editable)]
    check(len(options) == 1, "ambiguous feedback, a layer ID is required")
    return frame, options[0]


def scenario(out, sources, name):
    geometry = name=="orbit"
    folder = out/name
    logs = out/"evidence"/name
    logs.mkdir(parents=True)
    times = {}
    source = sources/("orbit" if geometry else "citrus-v1")
    originals = snapshot(source)
    check(originals, f"Missing input {source}")

    def cli(label, command, *args, status=0, root=True):
        t = time.monotonic()
        flags = ["--root",folder] if root else []
        result = run("app.studio", command, *flags, *args, status=status)
        times[label] = round(time.monotonic()-t, 3)
        print(f"{name} / {label}  {times[label]} s", flush=True)
        save(logs/(label+".json"),result)
        return result

    if geometry:
        operation, inputs = "create", ["--manifest", source/"manifest.json"]
    else:
        bind = ["--mapping",source/"media-map.json"]
        operation, inputs = "import-v1", ["--source",source/"task.json",*bind]
        export = cli("export-scan",operation,"--source",source,*bind,"--dry-run",root=False)
        check(export["scene_order"]==[7,19,4] and export["v1_gate"]=="passed", "incorrect V1 export import")
    scan = cli("scan",operation,*inputs,"--dry-run",root=False)
    check(not folder.exists() and scan["status"]=="ready", "scan must be read-only")
    baseline = cli("initialize",operation,*inputs)
    check(baseline["status"]=="verified", "invalid baseline")
    # From this point forward, all actions refer to the project alone.
    info = cli("inspect","inspect")
    if geometry:
        frame, option, value = 18, "--amplitude", 18
        scope = ["--scope","shared"]
        note = "开发验收。第 18 帧图形向右摆得太远，两处共用的摆动都收窄一些，保持片尾和轮廓。"
    else:
        frame, option, value = 120, "--y", 670
        scope = []
        note = "开发验收。第 120 帧字幕靠近操作区，向上移动，保持罐身和品牌文字可见。"
    feedback = dict(schema_version=1, revision=info["head"], author="Studio 开发验收", action="revise",
                    frames=[frame,frame+1], note=note, rule_id="editorial",
                    expected_input=info["review"]["input_sha256"])
    save(folder/"requests/feedback.json",feedback)
    cli("revise","review","--request","requests/feedback.json")
    base = snapshot(folder)
    # Fresh CLI process: read the recorded note, visible layer and permissions from the project only.
    fresh = cli("handoff", "inspect")
    at, layer = locate_feedback(fresh, option)
    check(frame == at and fresh["head"] == info["head"], "review location lost")
    args = ["--frame", at, "--layer", layer, option, value]
    plan = cli("proposal","propose-repair",*args,*scope)
    if geometry:
        local = cli("local-only","propose-repair",*args)
        check(len(plan["references"])==2 and local["estimated_encoded_frames"]==75, "lost shared dependency")
        bad = dict(plan["request"],authorized_scenes=[plan["references"][0]["scene_id"]])
    else:
        check(plan["applied_y"]==931 and plan["old_y"]==1104, "unexpected safe position")
        bad = dict(plan["request"],resolution="reject")
    check(snapshot(folder)==base, "proposals must be read-only")
    save(folder/"requests/refuse.json",bad)
    save(folder/"requests/change.json",plan["request"])
    base = snapshot(folder)
    blocked = cli("blocked","plan","--request","requests/refuse.json",status=3)
    check(blocked["code"]==("SHARED_SCOPE" if geometry else "PROTECTED_OVERLAP"), "wrong refusal")
    request = ["--request","requests/change.json"]
    check(plan==cli("plan","plan",*request) and base==snapshot(folder), "read-only plan mismatch")
    binding = [*request,"--expect-plan",plan["plan_id"]]
    a,b = next(p["frames"] for p in info["segments"] if p["transition"])
    cli("preview","render-range","--revision",info["head"],"--start",a-12,"--end",b+12,*binding)
    before = snapshot(folder)
    result = cli("apply","apply",*binding)
    counts = result["counts"]
    check(result["revision"]=="r0002" and counts["plate_frames"]==0 and counts["provider_calls"]==0,
          "unexpected publish or generation")
    after = snapshot(folder)
    check(all(after[k]==v for k,v in before.items() if k!="HEAD"), "modified a historical artifact")
    repeated = cli("replay","apply",*binding)
    check(repeated["replayed"] and not any(repeated["invocation_counts"].values()), "non-idempotent replay")
    for rev in ("r0001","r0002"):
        report = cli("verify-"+rev,"verify","--revision",rev)
        check(report["passed"] and report["media"]["timestamps_checked"]==info["total_frames"], "bad report")
    check(snapshot(folder)==after, "replay/verify had side effects")
    end = cli("current","inspect")
    check(end["head"]=="r0002" and end["review"]["state"]=="verified"
          and end["review"]["inactive_events"]==1 and not any(end["pending"].values()), "unexpected history")
    check(snapshot(source)==originals, "input changed")
    comparison, proof = report["comparison"], report["authorization"]
    actual = (counts["encoded_frames"],proof["changed_raw_frames"],comparison["reused_frames"])
    check(actual==((135,134,65) if geometry else (124,112,126)), str(actual))
    check(comparison["reused_differences"]==proof["raw_outside_changed_pixels"]==0, "scope mismatch")
    summary = dict(seconds=times, untouched_files=len(before)-1, source_files=len(originals),
                   verified=True, source_unchanged=True, replay_read_only=True, plan_read_only=True,
                   counts=counts, report=report, refusal=blocked["code"])
    save(logs/"acceptance.json",summary)
    return summary


def write_index(out, results, lab):
    html = Path(__file__).with_name("studio_m2.html").read_text("utf8")
    names = {"wave":"局部波动","squeeze":"非等比压缩","edge":"透明边沿损失","jitter":"单帧抖动"}
    rows = []
    for event in lab["results"]["evaluation/faults"]["score"]["events"]:
        metrics = event["metrics"]
        start, end = metrics["bad_intervals"][0]
        rows.append(f"<tr><td>{names[event['kind']]}</td><td>[{start}, {end})</td>"
                    f"<td>{metrics['duration_seconds']:.2f} s</td></tr>")
    html = html.replace("<!--EVENTS-->", "".join(rows))
    data = json.dumps({k:v["report"] for k,v in results.items()},ensure_ascii=False)
    (out/"index.html").write_text(html.replace("/*DATA*/",data.replace("<","\\u003c")),encoding="utf8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--sources", type=Path, help="reuse the two original generated fixture directories")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.sources:
        check(not out.is_relative_to(args.sources.resolve()), "use an output separate from the source")
    out.mkdir(parents=True,exist_ok=False)
    sources = args.sources or out/"sources"
    if not args.sources:
        run("app.studio.examples.citrus","--out",sources/"citrus-v1")
        run("app.studio.examples.orbit","--out",sources/"orbit")
    results = {name:scenario(out,sources,name) for name in ("soli","orbit")}
    run("app.studio.examples.rig_lab","--out",out/"rig")
    lab = json.loads((out/"rig/results.json").read_text("utf8"))
    check(lab["passed"], "fault regression failed")
    # Decode the actual bitstreams in a separate process that imports neither Studio nor Pillow.
    probe = subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("check_studio_m2.py")),
                            "--out", str(out)], check=True, timeout=900, capture_output=True)
    external = json.loads(probe.stdout)
    save(out/"evidence/independent.json", external)
    subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("exercise_studio_m2.py")),
                    "--out", str(out)], check=True, timeout=2400)
    checks = {name: json.loads((out/"evidence"/file).read_text("utf8")) for name, file in
              (("faults", "faults/summary.json"), ("restore", "restore/summary.json"),
               ("markers", "marker-contrast.json"))}
    save(out/"acceptance.json", dict(schema_version=1, projects=results, rig=lab,
                                     independent=external, **checks))
    write_index(out, results, lab)
    print(out/"index.html",flush=True)


if __name__=="__main__":
    main()
