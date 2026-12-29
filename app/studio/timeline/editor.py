"""Studio operations for timeline projects. Reuses the M1 repository, keys and writer."""
from __future__ import annotations

import re
from pathlib import Path
from time import monotonic

from ..media import Media
from ..models import StudioError, digest, require
from ..project import Repository, check_file, read_json, sha, write_json
from ..service import Studio, _io, _paths
from . import catalog, decisions, ingest, preview, review
from .checks import verify_assets
from .planning import bind_overlay, propose, repair_request
from .render import compose, counters
from .schema import EDITS, SCHEMA, Restore, edit
from .timing import segments


def result(receipt, replayed=False):
    stats = receipt["counts"]
    return dict(schema_version=1, format=SCHEMA, status="verified", revision=receipt["revision"],
                project_id=receipt["project_id"], parent=receipt["parent"], plan_id=receipt["plan_id"],
                replayed=replayed, counts=stats, invocation_counts={k: 0 for k in stats} if replayed else stats,
                summary=receipt["summary"], **_paths(receipt["revision"], True))


def initialize(root, source, *, v1=False, mapping=None, dry_run=False):
    tools = Media.discover()
    if v1:
        from .v1 import prepare
        draft, report = prepare(source, mapping, tools)
    else:
        draft = ingest.scan(source, tools)
        report = draft.report
    if dry_run:
        return report
    if not draft:
        raise StudioError("V1_BLOCKER" if report["status"] == "blocked" else "MAPPING_REQUIRED",
                          "V1 原有阻断仍然生效" if report["status"] == "blocked" else "需要显式入镜映射",
                          report=report)
    if not root:
        raise StudioError("USAGE", "写入工程需要指定 root", exit_code=2)
    repo = Repository(root)
    source_dirs = {Path(source).resolve() if Path(source).is_dir() else Path(source).resolve().parent}
    if mapping:
        source_dirs.add(Path(mapping).resolve().parent)
    if v1 and any(repo.root.is_relative_to(folder) for folder in source_dirs if folder == Path(source).resolve()
                  or (folder/"00_task.json").is_file()):
        raise StudioError("READ_ONLY_SOURCE", "不得在 V1 任务目录内创建工程", exit_code=2)
    with repo.writer(initialize=True), repo.build() as stage:
        repo.path("requests").mkdir()
        seq, nodes = ingest.materialize(draft, repo, tools, stage)
        record = compose(repo, tools, stage, seq, nodes)
        data = publish(repo, tools, stage, record, nodes)
        return {**data, "import_report": report}


def publish(repo, tools, stage, record, nodes, *, previous=None, plan=None, target=None):
    write_json(stage/"project.json", record.model_dump())
    final_sha = sha(stage/"final.mp4")
    start = monotonic()
    report, frames = verify_assets(repo, tools, record, stage, previous=previous, plan=plan, target=target,
                                   nodes=nodes, versions=tools.versions, build=True)
    nodes.append(dict(node="verify", action="checked", frames=record.creative.total,
                      seconds=round(monotonic()-start, 4)))
    write_json(stage/"frames.json", frames)
    start = monotonic()
    review.make(tools, stage, record, previous, plan, report, frames)
    nodes.append(dict(node="review", action="built", proxy_frames=sum(x["media"]["frames"] for x in report["loops"]),
                      seconds=round(monotonic()-start, 4)))
    write_json(stage/"verification.json", report)
    receipt = dict(schema_version=1, format=SCHEMA, revision=record.revision, parent=record.parent,
                   parent_receipt=previous.receipt_sha256 if previous else None, tools=tools.versions,
                   project_id=record.creative.project_id, run_id=stage.parent.name,
                   plan_id=plan["plan_id"] if plan else None, nodes=nodes, counts=counters(nodes),
                   summary=dict(passed=True, frames=record.creative.total, comparison=report["comparison"]))
    if previous:
        repo.load(previous.record.revision, repo.chain())
    for asset in record.assets():
        check_file(repo.root, asset.path, asset.sha256, asset.bytes)
    require(sha(stage/"final.mp4") == final_sha, "验收期间成片发生变化", file="final.mp4")
    repo.publish(stage, receipt)
    return result(receipt)


def _target(repo, chain, req):
    if not isinstance(req, Restore):
        return None
    ordered = list(chain)
    if (req.target_revision not in chain or req.base_revision not in chain or
            ordered.index(req.target_revision) < ordered.index(req.base_revision)):
        raise StudioError("INVALID_RESTORE", "恢复目标须为基线或更早的已提交版本")
    return repo.load(req.target_revision, chain)


class TimelineStudio(Studio):
    def _snapshot(self, revision=None):
        if revision is not None and (not isinstance(revision, str) or not re.fullmatch(r"r[0-9]{4,10}", revision)):
            raise StudioError("INVALID_REVISION", "版本号格式不正确", exit_code=2)
        chain = self._repo.chain()
        return self._repo.load(revision or next(iter(chain)), chain), chain

    @_io
    def inspect(self):
        snap, chain = self._snapshot()
        seq = snap.record.creative
        return dict(schema_version=1, format=SCHEMA, project_id=seq.project_id, title=seq.title,
                    head=snap.record.revision, parent=snap.record.parent, revisions=list(chain),
                    spec=seq.spec.model_dump(), total_frames=seq.total, budget=seq.budget.model_dump(),
                    scenes=[dict(**s.model_dump(), frames=[a, b]) for s, a, b in seq.timeline()],
                    effects=[e.model_dump() for e in seq.effects], segments=[p.describe() for p in segments(seq)],
                    assets=[dict(**a.model_dump(), path=a.path if a.use=="render" else None) for a in seq.assets],
                    origin=seq.origin, operations=list(EDITS), review=decisions.state(self._repo, snap),
                    request_schemas={k: v.model_json_schema() for k, v in EDITS.items()},
                    decision_schema=decisions.Decision.model_json_schema(),
                    pending=self._repo.pending(chain), artifacts=_paths(snap.record.revision, True))

    @_io
    def request(self, relative_path):
        return edit(read_json(self._repo.path(relative_path), request=True))

    @_io
    def plan(self, request):
        req = edit(request)
        snap, chain = self._snapshot()
        target = _target(self._repo, chain, req)
        item = catalog.binding(self._repo, snap.record.creative, req)
        return propose(snap, req, Media.discover().versions, target, item)[0]

    @_io
    def propose_repair(self, frame, layer_id, *, requested_y=None, amplitude_px=None, scope="local"):
        snap, _ = self._snapshot()
        req = repair_request(snap, frame, layer_id, requested_y=requested_y, amplitude_px=amplitude_px, scope=scope)
        return propose(snap, req, Media.discover().versions)[0]

    @_io
    def apply(self, request, *, expect_plan):
        req = edit(request)
        repo = self._repo
        with repo.writer():
            chain = repo.chain()
            for rev, (receipt, _) in chain.items():
                if expect_plan and receipt.get("plan_id") == expect_plan:
                    snap = repo.load(rev, chain)
                    if snap.plan["request"] != req.model_dump():
                        raise StudioError("STALE_PLAN", "已审计划与请求不符")
                    repo.load(snap.record.parent, chain)
                    _target(repo, chain, req)
                    require(counters(receipt["nodes"]) == receipt["counts"], "存档计数异常")
                    return result(receipt, replayed=True)
            previous = repo.load(next(iter(chain)), chain)
            tools = Media.discover()
            target = _target(repo, chain, req)
            item = catalog.binding(repo, previous.record.creative, req)
            plan, seq = propose(previous, req, tools.versions, target, item)
            if plan["plan_id"] != expect_plan:
                raise StudioError("STALE_PLAN", "计划摘要变化，请重新审阅", head=previous.record.revision)
            if plan["status"] == "unchanged":
                return dict(schema_version=1, status="unchanged", revision=previous.record.revision,
                            replayed=False, counts=counters([]), plan_id=expect_plan)
            with repo.build() as stage:
                write_json(stage/"plan.json", plan)
                bind_overlay(seq, plan, repo, stage.parent)
                nodes = []
                record = compose(repo, tools, stage, seq, nodes, parent=previous, plan=plan, target=target)
                return publish(repo, tools, stage, record, nodes, previous=previous, plan=plan, target=target)

    @_io
    def verify(self, revision):
        snap, chain = self._snapshot(revision)
        repo, tools = self._repo, Media.discover()
        rec, receipt = snap.record, snap.receipt
        parent = repo.load(rec.parent, chain) if rec.parent else None
        target = _target(repo, chain, edit(snap.plan["request"])) if snap.plan else None
        require(receipt["counts"] == counters(receipt["nodes"]), "执行次数与节点明细不符")
        archived = read_json(snap.directory/"verification.json")
        report, frames = verify_assets(repo, tools, rec, snap.directory, previous=parent, plan=snap.plan,
                                       target=target, nodes=receipt["nodes"], versions=receipt["tools"],
                                       legacy_report="min_contrast" not in archived["thresholds"]["relay"])
        require(digest(frames) == digest(read_json(snap.directory/"frames.json")), "逐帧复验与历史测量结果不同")
        review.check(tools, snap.directory, rec.creative, parent, report, archived)
        # A previous timeline/2 receipt may predate the supplemental raw-region proof.
        measured = report.copy()
        if "scope.json" not in receipt["files"]:
            measured.pop("authorization", None)
        require(measured == archived, "本次复验与原测量结果不同", code="REPORT_MISMATCH")
        return report

    @_io
    def render_range(self, revision, start, end, *, request=None, expect_plan=None):
        snap, chain = self._snapshot(revision)
        req = edit(request) if request is not None else None
        if req and revision != next(iter(chain)):
            raise StudioError("STALE_PLAN", "候选预览须以当前版为基线")
        return preview.range_preview(self._repo, Media.discover(), snap, start, end, req, expect_plan,
                                     _target(self._repo, chain, req))

    @_io
    def storyboard(self, revision):
        snap, _ = self._snapshot(revision)
        return preview.storyboard(self._repo, Media.discover(), snap)

    @_io
    def review(self, decision=None, *, revision=None):
        if decision is not None:
            if revision is not None:
                raise StudioError("USAGE", "提交人审意见时版本由意见文件指定", exit_code=2)
            return decisions.record_decision(self._repo, decision)
        snap, _ = self._snapshot(revision)
        return dict(schema_version=1, **decisions.state(self._repo, snap))

    @_io
    def asset_add(self, path, asset_id, *, use, audio="reject"):
        return catalog.register(self._repo, path, asset_id, use, audio)

    @_io
    def asset_list(self):
        snap, _ = self._snapshot()
        return catalog.listing(self._repo, snap.record.creative)

    @_io
    def plan_restore(self, revision):
        return self.plan(dict(schema_version=1, operation="restore", target_revision=revision,
                              base_revision=self._repo.head().revision))

    @_io
    def restore(self, revision, *, expect_plan):
        chain = self._repo.chain()
        base = next((r["parent"] for r, _ in chain.values() if expect_plan and r["plan_id"] == expect_plan),
                    next(iter(chain)))
        return self.apply(dict(schema_version=1, operation="restore", base_revision=base,
                               target_revision=revision), expect_plan=expect_plan)
