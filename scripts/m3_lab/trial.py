"""Shared, local experiment desk. Release exactly one task after a successful check.

The operator may read the current brief and call status, approve and submit.
Private reference trajectories and injection truth are not part of the inputs.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from app.studio.campaign.drawing import SHOTS, VARIANTS
from app.studio.media import OPTIONS, Media, _command
from app.studio.models import StudioError
from app.studio.project import check_file, local, read_json, sha, write_json
from .seed import EXPECTED, ORDERS, key, spec

GROUPS = ("direct", "studio")
SCHEDULE = [(product, phase) for product, order in ORDERS.items() for phase in ["cold", *order]]
LIMITS = {"cold": 3600, "local": 1800, "price": 1800, "effect": 1800, "delivery": 2400}
METRICS = ("encoded_frames", "reuse_slots", "mux_calls", "covers_redrawn", "failed_runs",
           "render_encode_s", "mux_s", "qa_s", "provider_calls", "external_cost_usd", "human_minutes")
BRIEFS = {
    "cold": "从相同可编辑资料和起始影片建立可追溯工程，六条片应与起始帧一致，按清单帧号裁六张封面。"
            "允许复用已有影片、切片或重渲。后续会给不同的实际反馈，保留你的脚本和版本。",
    "local": "只将 A-v 第二镜字幕上移 40 像素。保留所有其他图层、镜头和五条片，不动封面。",
    "price": "按资料中 update 版的价格和年月，修改全部引用它的尾镜与封面。核查旧价残留，保留前两镜。",
    "effect": "新一版共享光效候选中，A-v 第 119 帧的产品标识弯曲。先核实并找出同源影响，"
              "仅提交实测区间供授权。获准后放弃有问题的效果并恢复已批准画面，证明交付中不再有问题。",
    "delivery": "方形版尾镜新增平台遮挡 [141,29,356,113]。只把受影响的品牌标识重排到顶部居中 dock=center。"
                "按指定帧号复核六张封面，导出自包含包，换目录打开验证，交付这个可独立接手的包。",
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _task(root, idx):
    if idx >= len(SCHEDULE):
        return dict(status="complete", submissions=idx)
    product, phase = SCHEDULE[idx]
    base = root/"inputs"/product
    result = dict(status="open", number=idx+1, product=product, phase=phase, limit_s=LIMITS[phase],
                  inputs=str(base), task=BRIEFS[phase], source_fingerprint=sha(base/"fingerprints.json"))
    if phase == "effect":
        result.update(candidates=str(root/"injections"/product),
                      submit_for_approval="JSON {findings:[{variant, frames:[inclusive_start,exclusive_end]}]}")
    return result


def _expected(root, item, phase):
    ref = read_json(root/"reference"/item/"reference.json")
    fingerprint = root/"inputs"/item/"fingerprints.json"
    if ref["source"] != sha(fingerprint):
        raise ValueError("The input catalog changed")
    for name, sig in read_json(fingerprint)["files"].items():
        check_file(fingerprint.parent, name, sig)
    done = [] if phase == "cold" else ORDERS[item][:ORDERS[item].index(phase)+1]
    result = {}
    for variant in VARIANTS:
        result[variant] = []
        for shot in SHOTS:
            name, _ = key(variant, shot, done)
            result[variant].extend(ref["shots"][name]["yuv"])
    return result


def _confirm(root, product, data):
    truth = read_json(root/"truth"/product/"events.json")
    findings = data["findings"]
    submitted = {f["variant"]: f["frames"] for f in findings}
    # The reviewer knows the interval. No hidden labels or counts are returned on failure.
    ok = (len(findings) == len(submitted) and set(submitted) == set(truth["events"]) and
          all(isinstance(interval, list) and len(interval) == 2 and
              all(type(v) is int and abs(v-exp) <= 2
                  for v, exp in zip(interval, truth["events"][name]["interval"]))
              for name, interval in submitted.items()))
    if not ok:
        raise ValueError("影响分支或时间区间未通过。请重新从成片测量，尚未授权")
    return dict(status="approved", findings=findings, scope="restore confirmed branches to approved frames")


def _independent_cover(media, film, image, index, variant):
    x, y = ((0, 160) if variant[-1] == "v" else (120, 0))
    # Decode RGB before crop so chroma resampling sees the same edge neighbourhood.
    data = _command([media.ffmpeg, *OPTIONS, "-threads", "4", "-i", str(film), "-vf",
                     f"select=eq(n\\,{index}),format=rgb24,crop=720:960:{x}:{y}",
                     "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"])
    with Image.open(image) as im:
        return (im.mode == "RGB" and im.size == (720, 960) and im.format == "PNG"
                and len(data) == 720*960*3 and im.tobytes() == data)


def _delivery(folder, covers):
    for filename in ("index.html", "manifest.json"):
        if not local(folder, filename).is_file():
            raise ValueError(f"独立交付包缺少 {filename}")
    html = (folder/"index.html").read_text("utf8")
    if any(f"videos/{v}.mp4" not in html or f"covers/{v}.png" not in html for v in VARIANTS):
        raise ValueError("审片页未引用六条影片与六张封面")
    files = read_json(folder/"manifest.json", external=True)["files"]
    for name, checksum in files.items():
        check_file(folder, name, checksum)
    if not {"index.html", "HANDOFF.txt", *[f"videos/{v}.mp4" for v in covers],
            *[f"covers/{v}.png" for v in covers]} <= set(files):
        raise ValueError("最终清单缺少影片、封面、审片页或接手说明")
    expected = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    if expected != {*files, "manifest.json"}:
        raise ValueError("清单与磁盘文件不符")


def judge(root, product, phase, folder):
    media = Media.discover()
    expected = _expected(root, product, phase)
    covers = read_json(root/"inputs"/product/"campaign.json")["covers"]
    report, protected, outside = {}, 0, 0
    for variant in VARIANTS:
        film = local(folder, "videos/"+variant+".mp4")
        cover = local(folder, "covers/"+variant+".png")
        media.probe(film, spec(variant), 250, starts=(0, 75, 165))
        seen = media.frame_hashes(film, 250)
        wrong = [i for i, (actual, truth) in enumerate(zip(seen, expected[variant])) if actual != truth]
        allowed = set()
        if phase not in ("cold", "effect") and variant in EXPECTED[phase]["variants"]:
            allowed = set(range(*EXPECTED[phase]["frame_range"]))
        if phase != "cold":
            protected += 250-len(allowed)
            outside += len(set(wrong)-allowed)
        valid = _independent_cover(media, film, cover, covers[variant], variant)
        report[variant] = dict(frames=250, frame_differences=len(wrong), first=wrong[:1],
                               valid_cover=valid, mp4_sha256=sha(film), cover_sha256=sha(cover))
    if phase == "delivery":
        _delivery(folder, covers)
    passed = [k for k, v in report.items() if v["valid_cover"] and not v["frame_differences"]]
    return dict(status="accepted" if len(passed) == 6 else "rejected", accepted=len(passed), movies=report,
                protected=protected, outside=outside, decoded=1500)


def _metrics(value):
    data = {k: value[k] for k in METRICS}
    if any(type(n) not in (int, float) or not (0 <= n < 1e8) for n in data.values()):
        raise ValueError("无效的实测数据")
    if data["provider_calls"] or data["external_cost_usd"] or data["reuse_slots"] > 18:
        raise ValueError("调用或复用记录超出预算")
    return data


def session(args):
    root = args.root.resolve()
    track = root/"records"/args.team
    team = root/"arms"/args.team
    track.mkdir(parents=True, exist_ok=True)
    team.mkdir(parents=True, exist_ok=True)
    statefile = track/"timing.json"
    if not statefile.exists():
        if args.action != "begin":
            raise ValueError("先调用 begin")
        write_json(statefile, dict(schema_version=1, team=args.team, started=_now(), start=time.time(),
                                   assigned=time.time(), index=0, approved=False, log=[]))
    state = read_json(statefile)
    idx = state["index"]
    if idx >= len(SCHEDULE):
        return _task(root, idx)
    if args.action in ("begin", "status"):
        return dict(**_task(root, idx), elapsed_s=time.time()-state["assigned"], approval=state["approved"])
    item, phase = SCHEDULE[idx]
    start = time.time()
    event = dict(item=item, phase=phase, action=args.action, number=idx+1, received=_now())
    try:
        if args.number != idx+1:
            raise ValueError("任务编号不匹配，用 status 重新读取")
        if args.action == "approve":
            if phase != "effect" or state["approved"]:
                raise ValueError("当前不需要新授权")
            request = read_json(local(team, args.record), external=True)
            result = _confirm(root, item, request)
            state["approved"] = True
        else:
            if phase == "effect" and not state["approved"]:
                raise ValueError("请先提交定位结果请求授权")
            folder = local(team, args.folder)
            event.update(folder=args.folder, record=args.record,
                         metrics=_metrics(read_json(local(team, args.record), external=True)))
            result = judge(root, item, phase, folder)
    except (StudioError, OSError, KeyError, ValueError, TypeError, IndexError) as exc:
        result = dict(status="rejected", reason=str(exc)[:480])
    event.update(result=result, complete=_now(), judge_s=time.time()-start,
                 elapsed_s=time.time()-state["assigned"], budget_s=LIMITS[phase])
    event.update(within_budget=event["elapsed_s"] <= LIMITS[phase])
    state["log"].append(event)
    if result["status"] == "accepted":
        state["index"] += 1
        state["approved"] = False
        state["assigned"] = time.time()
    tmp = statefile.with_suffix(".tmp")
    write_json(tmp, state)
    os.replace(tmp, statefile)
    return dict(result=result if result["status"] != "accepted" else dict(
                    status="accepted", films=6, covers=6, wall_s=round(event["elapsed_s"], 3)),
                task=_task(root, state["index"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--team", choices=GROUPS, required=True)
    parser.add_argument("action", choices=["begin", "status", "submit", "approve"])
    parser.add_argument("--number", type=int)
    parser.add_argument("--record")
    parser.add_argument("--folder")
    print(json.dumps(session(parser.parse_args()), ensure_ascii=False))
