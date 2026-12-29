"""Campaign SDK. The CLI and the experiment use exactly these entry points."""
from __future__ import annotations

import shutil

from ..media import Media
from ..models import StudioError, require
from ..project import local, read_json, write_json
from ..service import _io
from .constraints import artwork, preflight
from .diagnosis import diagnose, load_case
from .drawing import SHOTS, VARIANTS
from .planning import make
from .render import execute
from .repository import CampaignRepository, freeze, paths, read_sources
from .review import credits, review
from .schema import FORMAT, Repair, Restore, Settings, parse


def _result(receipt, *, replayed=False):
    version = receipt["revision"]
    return dict(schema_version=1, format=FORMAT, project_id=receipt["project_id"], revision=version,
                status="verified", plan_id=receipt["plan_id"], replayed=replayed,
                counts=receipt["counts"], invocation_counts=(
                    {k: 0 for k in receipt["counts"]} if replayed else receipt["counts"]),
                seconds=receipt["seconds"], review=f"revisions/{version}/index.html",
                verification=f"revisions/{version}/verification.json",
                variants=list(VARIANTS))


class Campaign:
    def __init__(self, root):
        self.repo = CampaignRepository(root)

    @classmethod
    def open(cls, root):
        return cls(root)

    @classmethod
    @_io
    def create(cls, root, manifest, *, dry_run=False):
        doc, files = read_sources(manifest)
        art = artwork(doc, files)
        settings = Settings(price_id=doc.price_id, covers=doc.covers.copy())
        geometry = preflight(doc, art, settings)
        if dry_run:
            return dict(schema_version=1, format=FORMAT, status="validated", project_id=doc.project_id,
                        variants=list(VARIANTS), geometry=geometry, provider_calls=0,
                        reference_only=[], editable=["caption", "price_edition", "logo_dock", "cover_frame"])
        if root is None:
            raise StudioError("USAGE", "创建时请指定工程目录", exit_code=2)
        instance, media = cls(root), Media.discover()
        repo = instance.repo
        with repo.writer(initialize=True), repo.build() as stage:
            doc = freeze(repo, doc, files)
            art = artwork(doc, paths(repo.root, doc))
            return instance._commit(media, stage, make(doc, art, media), None)

    @_io
    def inspect(self, revision=None):
        chain = self.repo.chain()
        snap = self.repo.load(revision, chain)
        return dict(schema_version=1, format=FORMAT, project_id=snap.doc.project_id, head=next(iter(chain)),
                    revision=snap.revision, history=list(chain), receipt=snap.receipt_hash,
                    settings=snap.settings.model_dump(), variants=snap.refs, shots=list(SHOTS),
                    starts=snap.doc.starts, frames=snap.doc.total, facts=snap.doc.facts.model_dump(
                        exclude={"outline"}), brand=snap.doc.brand.model_dump(), covers=snap.project["covers"],
                    review=f"revisions/{snap.revision}/index.html", pending=self.repo.pending(chain),
                    operations=["move_caption", "change_price", "protect_square_logo", "select_cover",
                                "repair_effect", "restore"])

    def _build(self, media, snap, req, chain):
        if snap.revision != req.base_revision:
            raise StudioError("STALE_PLAN", "只允许基于当前 HEAD 修改", head=snap.revision)
        target = self.repo.load(req.revision, chain) if isinstance(req, Restore) else None
        if target and target.doc != snap.doc:
            raise StudioError("INVALID_RESTORE", "恢复目标的商品或素材不匹配")
        case = load_case(self.repo, snap, req.case_id) if isinstance(req, Repair) else None
        art = artwork(snap.doc, paths(self.repo.root, snap.doc))
        return make(snap.doc, art, media, previous=snap, req=req, target=target, case=case)

    @_io
    def request(self, name):
        return read_json(self.repo.path(name), request=True)

    @_io
    def plan(self, request):
        req = parse(request)
        chain = self.repo.chain()
        return self._build(Media.discover(), self.repo.load(chain=chain), req, chain).plan

    @_io
    def apply(self, request, *, expect_plan):
        req = parse(request)
        repo = self.repo
        with repo.writer():
            chain = repo.chain()
            for version, (receipt, _) in chain.items():
                if receipt.get("plan_id") == expect_plan:
                    historical = repo.load(version, chain)
                    if historical.plan["request"] != req.model_dump():
                        raise StudioError("STALE_PLAN", "该计划摘要对应其他请求")
                    return _result(receipt, replayed=True)
            snap = repo.load(chain=chain)
            media = Media.discover()
            build = self._build(media, snap, req, chain)
            if build.plan["plan_id"] != expect_plan:
                raise StudioError("STALE_PLAN", "计划或预算已变化", actual=build.plan["plan_id"])
            with repo.build() as stage:
                return self._commit(media, stage, build, snap)

    def _commit(self, media, stage, build, previous):
        plan, doc = build.plan, build.doc
        parent = previous.revision if previous else None
        revision = f"r{int(parent[1:])+1:04d}" if parent else "r0001"
        segments, frames, verification = execute(self.repo, media, stage, revision, build, previous)
        if build.case:
            dest = stage/"evidence"
            dest.mkdir()
            case = build.case
            for finding in case["findings"]:
                name = finding["evidence"]
                image = self.repo.path(f"cases/{case['case_id']}/{name}")
                shutil.copyfile(image, local(dest, name))
            verification["repair"] = dict(case_id=case["case_id"], report=case["report"],
                                          affected=case["affected"], after_approved_frame_differences=0,
                                          method="discard_refracted_candidate_and_recover_verified_sources")
        project = dict(schema_version=1, format=FORMAT, revision=revision, parent=parent,
                       manifest=doc.model_dump(), settings=build.settings.model_dump(),
                       engine=plan["engine"], refs=plan["refs"], covers=verification["covers"])
        write_json(stage/"project.json", project)
        write_json(stage/"plan.json", plan)
        write_json(stage/"frames.json", dict(schema_version=1, variants=frames))
        write_json(stage/"segments.json", dict(schema_version=1, segments=segments))
        write_json(stage/"verification.json", verification)
        (stage/"credits.txt").write_text(credits(doc), encoding="utf8")
        review(stage, doc, build.settings, revision, plan, verification)
        receipt = dict(schema_version=1, format=FORMAT, project_id=doc.project_id, revision=revision,
                       parent=parent, parent_receipt=plan["base_receipt"], plan_id=plan["plan_id"],
                       counts=verification["counts"], seconds=verification["seconds"], run_id=stage.parent.name)
        # A late change to materials or a baseline must not become a committed revision.
        paths(self.repo.root, doc)
        if previous:
            require(self.repo.load().receipt_hash == previous.receipt_hash, "基线已变", code="BASE_CHANGED")
        self.repo.publish(stage, receipt)
        return _result(receipt)

    @_io
    def diagnose(self, source, *, variant, frame):
        with self.repo.writer():
            snap = self.repo.load()
            art = artwork(snap.doc, paths(self.repo.root, snap.doc))
            return diagnose(self.repo, Media.discover(), snap, art, source, variant, frame)

    @_io
    def verify(self, revision=None, *, ocr_model=None):
        from .delivery import verify_snapshot
        snap = self.repo.load(revision)
        return verify_snapshot(self.repo.root, snap, Media.discover(), ocr_model=ocr_model)

    @_io
    def export(self, destination, revision=None):
        from .delivery import export
        return export(self.repo, self.repo.load(revision), destination)

    @staticmethod
    @_io
    def verify_export(source, *, ocr_model=None):
        from .delivery import verify_export
        return verify_export(source, ocr_model=ocr_model)

    @_io
    def branch(self, destination, revision=None):
        from .delivery import branch
        return branch(self.repo, destination, revision)
