"""Offline evidence from the actual two MP4s. The renderer never receives review annotations."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from ..models import require
from ..project import sha
from .decisions import fingerprint
from .preview import contact, loops, picks_from_video
from .render import rgb_hash
from .timing import segments


def _samples(seq, report, plan):
    picks = {}
    for p in segments(seq):
        if p.relay:
            item = next(t for t in report["transitions"] if t["id"] == p.relay.id)
            i = item["worst_frame"]
            picks.setdefault(i, []).append(f"交接 · {p.relay.id}")
        elif plan and p.key in plan["compute_scope"]["reuse"]:
            picks.setdefault((p.start+p.end)//2, []).append("复用 · "+p.inputs[0][0].id)
        else:
            picks.setdefault((p.start+p.end)//2, []).append("主体 · "+p.inputs[0][0].id)
    for name, stats in report["rigidity"].items():
        if stats["worst_frame"] is not None:
            picks.setdefault(stats["worst_frame"], []).append("轮廓 · "+name)
    if plan and plan.get("references"):
        for ref in plan["references"]:
            a, b = ref["frames"]
            picks.setdefault(a+(b-a)//4, []).append("共享 · "+ref["scene_id"])
    audit = report.get("authorization", {})
    spans = audit.get("changed_raw_spans", [])
    if spans:
        picks.setdefault(spans[0][0], []).append("改动起点")
        picks.setdefault(spans[-1][1]-1, []).append("改动终点")
    if "peak_change_frame" in audit:
        picks.setdefault(audit["peak_change_frame"], []).append("变化像素最多")
    if audit.get("worst_frame") is not None:
        picks.setdefault(audit["worst_frame"], []).append("框外误差最高")
    return picks


def make(tools, directory, record, previous, plan, report, frame_data):
    seq = record.creative
    folder = directory/"review"
    folder.mkdir()
    report["loops"] = loops(tools, directory, seq)
    report["storyboard"] = contact(tools, seq, directory/"final.mp4", folder/"storyboard.png")
    frames = frame_data["rows"]
    samples = []
    for i, labels in sorted(_samples(seq, report, plan).items()):
        row = frames[i]
        sample = dict(frame=i, scene_id=row["scene_id"], label=" · ".join(labels), layers=row["layers"], light=row.get("light"),
                      protected=[p.box for s in seq.scenes if s.id == row["scene_id"] for p in s.protected
                                 if p.start <= row["local_frame"] < (p.end or s.length)])
        samples.append(sample)
    indexed = {s["frame"]:s for s in samples}
    videos = [("after", directory/"final.mp4")]
    if previous:
        videos.append(("before", previous.directory/"final.mp4"))
    for which, path in videos:
        for i, im in picks_from_video(tools, path, seq.spec, indexed):
            name = f"{which}-{i}.png"
            im.save(folder/name)
            indexed[i][which] = name
            indexed[i][which+"_rgb"] = rgb_hash(im)
    report["stills"] = samples
    data = dict(title=seq.title, revision=record.revision, parent=record.parent, width=seq.spec.width,
                height=seq.spec.height, frames=seq.total, fps=seq.spec.fps[0]/seq.spec.fps[1],
                plan=plan, samples=samples, transitions=report["transitions"], loops=report["loops"],
                rig=report["rigidity"], captions=report["captions"], review_input=fingerprint(record, report),
                issues=[f for f in report["findings"] if f.get("severity") == "REVIEW"],
                manual=report["manual_review"], parts=[p.describe() for p in segments(seq)],
                results=report["comparison"], authorization=report.get("authorization"))
    template = Path(__file__).with_name("review.html").read_text("utf8")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    (folder/"index.html").write_text(template.replace("/*REPORT*/", payload), "utf-8")


def check(tools, directory, seq, previous, report, archived):
    require((directory/"review/index.html").is_file(), "缺少审片页")
    for loop in archived["loops"]:
        path = directory/loop["video"]
        w, h = loop["media"]["size"]
        spec = seq.spec.model_copy(update=dict(width=w, height=h))
        a, b = loop["frames"]
        require(loop["media"]["sha256"] == sha(path), "接镜预览摘要异常", file=loop["video"])
        tools.probe(path, spec, b-a)
    indexed = {s["frame"]:s for s in archived["stills"]}
    for which, folder in (("after", directory), ("before", previous.directory if previous else None)):
        if not folder:
            continue
        for i, frame in picks_from_video(tools, folder/"final.mp4", seq.spec, indexed):
            s = indexed[i]
            with Image.open(directory/"review"/s[which]) as im:
                require(s[which+"_rgb"] == rgb_hash(im) == rgb_hash(frame),
                        "审片证据像素与成片不一致", frame=i, file=s[which])
    for key in ("loops", "storyboard", "stills"):
        report[key] = archived[key]
