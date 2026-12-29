"""Human opinions are append-only events, separate from immutable engineering receipts."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import Literal

from pydantic import Field

from ..models import Digest, RevisionID, Strict, StudioError, Version, digest, require
from ..project import read_json, write_json
from .planning import RULES
from .schema import Span, parse

REVIEW_RULES = [*RULES, "editorial/1", "transition.speed/1"]


class Decision(Strict):
    schema_version: Version
    revision: RevisionID
    action: Literal["accept", "revise", "waive"]
    author: str = Field(min_length=1, max_length=120)
    rule_id: str = Field(min_length=1, max_length=120)
    frames: Span
    target: str | None = None
    note: str = Field(min_length=1, max_length=1500)
    expected_input: Digest | None = None


def fingerprint(record, report):
    return digest(dict(input=record.model_dump(), frames=report["frame_digest"], rules=REVIEW_RULES,
                       thresholds=report["thresholds"]))


def _read(repo):
    file = repo.path("decisions.json")
    rows = read_json(file).get("events") if file.exists() else []
    require(isinstance(rows, list), "人审记录格式不正确")
    previous = None
    for row in rows:
        require(isinstance(row, dict) and row.get("previous") == previous and
                row.get("hash") == digest({k: v for k, v in row.items() if k != "hash"}),
                "人审记录顺序或摘要不一致", file="decisions.json")
        previous = row["hash"]
    return rows


def state(repo, snap):
    report = read_json(snap.directory/"verification.json")
    key = fingerprint(snap.record, report)
    total = snap.record.creative.total
    rows = _read(repo)
    active = [e for e in rows if e["input"] == key and e["receipt"] == snap.receipt_sha256]
    covered = [None]*total
    outstanding = {(f["rule_id"], f["target"], tuple(f["frames"]))
                   for f in report["findings"] if f.get("severity") == "REVIEW"}
    for e in active:
        d = e["decision"]
        a, b = d["frames"]
        if d["action"] == "waive":
            outstanding.discard((d["rule_id"], d["target"], (a, b)))
        else:
            covered[a:b] = [d["action"]]*(b-a)
    result = "verified"
    if "revise" in covered:
        result = "changes_requested"
    elif (not outstanding and all(value == "accept" for value in covered)
          and snap.record.creative.origin.get("v1_gate") != "unknown"):
        result = "approved"
    return dict(state=result, revision=snap.record.revision, input_sha256=key, active=active,
                inactive_events=len(rows)-len(active), accepted_frames=covered.count("accept"),
                unresolved=[dict(rule_id=r, target=t, frames=list(f)) for r, t, f in sorted(outstanding)])


def record_decision(repo, request):
    d = parse(Decision, request)
    with repo.writer():
        chain = repo.chain()
        if d.revision != next(iter(chain)):
            raise StudioError("STALE_REVIEW", "只能评审当前通过版", head=next(iter(chain)))
        snap = repo.load(d.revision, chain)
        current = state(repo, snap)
        if d.expected_input and d.expected_input != current["input_sha256"]:
            raise StudioError("STALE_REVIEW", "输入或评审规则已经变化")
        a, b = d.frames
        if not (0 <= a < b <= snap.record.creative.total and d.author.strip() and d.note.strip()):
            raise StudioError("INVALID_REVIEW", "请填写评审人、原话和合法帧区间", exit_code=2)
        if d.action == "waive":
            if (not d.expected_input or d.rule_id != "transition.speed" or
                    dict(rule_id=d.rule_id, target=d.target, frames=d.frames) not in current["unresolved"]):
                raise StudioError("NON_WAIVABLE", "仅能豁免当前未处理的精确接镜速度提示，须绑定输入摘要")
        elif d.rule_id != "editorial":
            raise StudioError("NON_WAIVABLE", "接受或修改意见仅适用于 editorial，硬性检查不可跳过")
        events = _read(repo)
        row = dict(decision=d.model_dump(), input=current["input_sha256"], receipt=snap.receipt_sha256,
                   rules=REVIEW_RULES, previous=events[-1]["hash"] if events else None,
                   saved_at=datetime.now(timezone.utc).isoformat())
        events.append(dict(**row, hash=digest(row)))
        tmp = repo.path(f"decisions-{uuid.uuid4().hex}.tmp")
        write_json(tmp, dict(schema_version=1, events=events))
        os.replace(tmp, repo.path("decisions.json"))
        return dict(schema_version=1, **state(repo, snap))
