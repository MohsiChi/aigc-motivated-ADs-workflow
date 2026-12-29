"""Synchronous public Studio interface. The CLI is only a JSON adapter."""
from __future__ import annotations

import functools
import re
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING

from . import media
from .checks import verify_files
from .models import MoveRequest, StudioError, digest, require
from .planner import plan_edit, revised
from .project import Repository, check_file, read_json, sha, write_json
from .render import Render

if TYPE_CHECKING:
    from .campaign import Campaign


def _io(fn):
    @functools.wraps(fn)
    def invoke(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except OSError as exc:
            raise StudioError("IO_ERROR", "本地读写失败", exit_code=4, file=exc.filename,
                              reason=str(exc)) from exc
    return invoke


def _paths(revision, has_parent):
    base = f"revisions/{revision}/"
    return dict(video=base+"final.mp4", verification=base+"verification.json",
                receipt=base+"receipt.json", frames=base+"frames.json",
                review=base+"review/index.html" if has_parent else None)


def _result(receipt, replayed=False):
    counts = receipt["counts"]
    return dict(schema_version=1, project_id=receipt["project_id"], revision=receipt["revision"],
                parent=receipt["parent"], status="verified", plan_id=receipt["plan_id"], replayed=replayed,
                counts=counts, invocation_counts={k: 0 for k in counts} if replayed else counts,
                nodes=receipt["nodes"], summary=receipt["summary"],
                **_paths(receipt["revision"], bool(receipt["parent"])))


def _audit(record, plan, counts, nodes):
    """Compare the measured run to the approved scope, including the absence of extra calls."""
    project = record.creative
    edited = plan["editable_scope"]["scene_id"] if plan else None
    updated = [s for s in project.scenes if not plan or s.id == edited]
    encoded = sum(s.length for s in updated)
    expected = dict(plate_calls=0 if plan else len(updated), plate_frames=0 if plan else project.total,
                    encode_calls=len(updated), encoded_frames=encoded,
                    composed_frames=sum(s.length for s in updated if s.layers), mux_calls=1,
                    reused_clips=len(project.scenes)-len(updated), reused_frames=project.total-encoded,
                    provider_calls=0, external_cost_usd=0)
    require(counts == expected, "实际执行次数超出授权范围", code="RUN_SCOPE", expected=expected, actual=counts)
    for s in project.scenes:
        encoded_nodes = [n for n in nodes if n["node"] == f"encode:{s.id}"]
        clip = record.clips[s.id]
        require(len(encoded_nodes) == 1 and encoded_nodes[0]["key"] == clip.node_key
                and encoded_nodes[0]["output"] == clip.file.path, "节点与片段不一致", scene_id=s.id)
    if plan:
        scope = plan["compute_scope"]
        for action, names in (("reused", scope["reuse"]), ("computed", scope["recompute"])):
            observed = [n["node"] for n in nodes if (n["action"] == "reused") == (action == "reused")]
            require(sorted(observed) == sorted(names), "实际执行节点与计划不一致",
                    code="RUN_SCOPE", expected=names, actual=observed)


def _summary(evidence, record, plan):
    summary = evidence.summary
    summary["project_id"] = record.creative.project_id
    summary["artifacts"] = _paths(record.revision, bool(plan))
    summary["findings"] = []
    if plan:
        for finding in plan["findings"]:
            summary["findings"].append({**finding, "status": "resolved", "verified_in": record.revision,
                                        "actual_y": plan["applied_y"],
                                        "evidence": summary["artifacts"]["review"]})
    return summary


class Studio:
    def __init__(self, root):
        self._repo = Repository(root)

    @classmethod
    def open(cls, root: str | Path) -> Studio | Campaign:
        studio = cls(root)
        if cls is Studio and studio._repo.path("HEAD").is_file():
            latest, _ = next(iter(studio._repo.chain().values()))
            if latest.get("format") == "campaign/3":
                from .campaign import Campaign
                return Campaign(root)
            if latest.get("format") == "timeline/2":
                from .timeline.editor import TimelineStudio
                return TimelineStudio(root)
        return studio

    @staticmethod
    @_io
    def create(root, manifest, *, dry_run=False):
        """Import a self-contained manifest, or inspect it without creating a project."""
        from .timeline.editor import initialize
        return initialize(root, manifest, dry_run=dry_run)

    @staticmethod
    @_io
    def import_v1(root, source, *, mapping=None, dry_run=False):
        """Import a V1 snapshot or bundle using an explicit mapping of permitted assets."""
        from .timeline.editor import initialize
        return initialize(root, source, mapping=mapping, v1=True, dry_run=dry_run)

    @staticmethod
    def doctor() -> dict:
        return media.doctor()

    @classmethod
    @_io
    def demo(cls, root: str | Path) -> dict:
        from .examples import cup

        studio = cls.open(root)
        repo = studio._repo
        tools = media.Media.discover()
        with repo.writer(initialize=True), repo.build() as stage:
            render = Render(repo, tools, stage)
            project = cup.build(render)
            record = render.render(project)
            repo.path("requests").mkdir()
            requests = ["requests/raise-caption.json", "requests/strict.json"]
            write_json(repo.path(requests[0]), cup.REQUEST)
            write_json(repo.path(requests[1]), dict(cup.REQUEST, resolution="reject"))
            result = studio._finish(record, render, None, None)
            return {**result, "requests": requests}

    @_io
    def inspect(self) -> dict:
        repo = self._repo
        chain = repo.chain()
        snap = repo.load(next(iter(chain)), chain)
        record, project = snap.record, snap.record.creative
        scenes = []
        for s, a, b in project.timeline():
            layers = [dict(id=l.id, text=l.text, box=l.bounds(), y=l.y, x=l.x,
                           width=l.width, height=l.height, asset=l.card.path,
                           editable=["y"] if l.editable_y and not s.locked else []) for l in s.layers]
            protected = [dict(id=p.id, box=p.box, clearance_px=p.clearance_px,
                              frames=[a+p.start, a+(p.end or s.length)]) for p in s.protected]
            scenes.append(dict(id=s.id, frames=[a, b], locked=s.locked, safe=s.safe, layers=layers,
                               protected=protected, plate=s.plate.path, clip=record.clips[s.id].file.path))
        return dict(schema_version=1, project_id=project.project_id, title=project.title,
                    head=record.revision, parent=record.parent, revisions=list(chain), scenes=scenes,
                    spec=project.spec.model_dump(), total_frames=project.total, budget=project.budget.model_dump(),
                    operations=["move_layer_y"], request_schema=MoveRequest.model_json_schema(),
                    pending=repo.pending(chain), artifacts=_paths(record.revision, bool(record.parent)))

    @_io
    def request(self, relative_path: str) -> MoveRequest:
        return self._repo.request(relative_path)

    @_io
    def plan(self, request: MoveRequest | dict) -> dict:
        request = MoveRequest.parse(request)
        chain = self._repo.chain()
        snap = self._repo.load(next(iter(chain)), chain)
        return plan_edit(snap.record.creative, snap.record.revision, snap.receipt_sha256, request,
                         media.Media.discover().versions)

    @_io
    def apply(self, request: MoveRequest | dict, *, expect_plan: str) -> dict:
        request = MoveRequest.parse(request)
        repo = self._repo
        with repo.writer():
            chain = repo.chain()
            # Search only committed receipts, even if an interrupted candidate has the same plan.
            for revision, (receipt, _) in chain.items():
                if receipt.get("plan_id") and receipt["plan_id"] == expect_plan:
                    snap = repo.load(revision, chain)
                    if snap.plan["request"] != request.model_dump():
                        raise StudioError("STALE_PLAN", "请求与已审阅计划不符")
                    repo.load(snap.record.parent, chain)
                    _audit(snap.record, snap.plan, receipt["counts"], receipt["nodes"])
                    return _result(receipt, replayed=True)
            previous = repo.load(next(iter(chain)), chain)
            base = previous.record
            tools = media.Media.discover()
            plan = plan_edit(base.creative, base.revision, previous.receipt_sha256, request, tools.versions)
            if plan["plan_id"] != expect_plan:
                raise StudioError("STALE_PLAN", "计划摘要已变化，请重新审阅", head=base.revision)
            if plan["status"] == "unchanged":
                return dict(schema_version=1, status="unchanged", revision=base.revision, replayed=False,
                            plan_id=expect_plan, counts={key: 0 for key in previous.receipt["counts"]})
            with repo.build() as stage:
                write_json(stage/"plan.json", plan)
                render = Render(repo, tools, stage)
                record = render.render(revised(base.creative, plan), previous=base, plan=plan)
                return self._finish(record, render, previous, plan)

    def _finish(self, record, render, previous, plan):
        repo, stage = self._repo, render.stage
        write_json(stage/"project.json", record.model_dump())
        final_sha = sha(stage/"final.mp4")
        started = monotonic()
        evidence = verify_files(repo, render.media, record, stage, previous=previous, plan=plan,
                                build=True, nodes=render.nodes)
        report = _summary(evidence, record, plan)
        write_json(stage/"frames.json", evidence.frames)
        render.nodes.append(dict(node="verify", action="checked", frames=record.creative.total,
                                 seconds=round(monotonic()-started, 4)))
        if plan:
            from .review import inspect_pictures, make_review

            started = monotonic()
            make_review(stage, evidence, record, plan)
            report["evidence_images"] = inspect_pictures(stage, evidence, report["zoom_crop"])
            render.nodes.append(dict(node="review", action="built", seconds=round(monotonic()-started, 4)))
        write_json(stage/"verification.json", report)
        _audit(record, plan, render.counts, render.nodes)
        receipt = dict(schema_version=1, revision=record.revision, parent=record.parent,
                       parent_receipt=previous.receipt_sha256 if previous else None,
                       project_id=record.creative.project_id, run_id=stage.parent.name,
                       plan_id=plan["plan_id"] if plan else None, tools=render.media.versions,
                       nodes=render.nodes, counts=render.counts,
                       summary=dict(passed=True, media_frames=report["media"]["frames"],
                                    visual_frames=report["visual"]["frames_checked"],
                                    comparison=report["comparison"]))
        if previous:
            repo.load(record.parent, repo.chain())
        for asset in record.assets():
            check_file(repo.root, asset.path, asset.sha256, asset.bytes)
        require(sha(stage/"final.mp4") == final_sha, "验收过程中成片发生变化", file="final.mp4")
        repo.publish(stage, receipt)
        return _result(receipt)

    @_io
    def verify(self, revision: str) -> dict:
        if not isinstance(revision, str) or not re.fullmatch(r"r[0-9]{4,10}", revision):
            raise StudioError("INVALID_REVISION", "版本号格式不正确", exit_code=2)
        repo = self._repo
        chain = repo.chain()
        current = repo.load(revision, chain)
        record, receipt = current.record, current.receipt
        previous = repo.load(record.parent, chain) if record.parent else None
        _audit(record, current.plan, receipt["counts"], receipt["nodes"])
        evidence = verify_files(repo, media.Media.discover(), record, current.directory,
                                previous=previous, plan=current.plan, nodes=receipt["nodes"])
        require(digest(read_json(current.directory/"frames.json")) == digest(evidence.frames),
                "逐帧复算与存档不一致", file=f"revisions/{revision}/frames.json")
        summary = _summary(evidence, record, current.plan)
        archived = read_json(current.directory/"verification.json")
        if current.plan:
            from .models import inside
            from .review import inspect_pictures

            crop = archived.get("zoom_crop")
            require(isinstance(crop, list) and len(crop) == 4 and all(type(v) is int for v in crop)
                    and inside(crop, record.creative.spec.size), "审片放大范围无效", file="verification.json")
            summary["zoom_crop"] = crop
            summary["evidence_images"] = inspect_pictures(current.directory, evidence, crop)
        # The local binary versions can differ. Measurements, persisted evidence and scopes may not.
        require({**archived, "tools": summary["tools"]} == summary, "复验与存档测量结果不一致",
                code="REPORT_MISMATCH", file=f"revisions/{revision}/verification.json")
        return summary
