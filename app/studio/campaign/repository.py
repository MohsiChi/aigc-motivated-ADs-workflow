"""Campaign snapshots use the existing Studio lock, object store and atomic HEAD."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from ..models import Asset, StudioError, digest, require
from ..project import Repository, check_file, local, read_json
from .drawing import SHOTS, VARIANTS
from .planning import bindings
from .schema import FORMAT, Manifest, Settings, parse


@dataclass
class CampaignSnapshot:
    directory: Path
    receipt: dict
    receipt_hash: str
    project: dict
    doc: Manifest
    settings: Settings
    segments: dict
    frames: dict
    plan: dict

    @property
    def refs(self):
        return self.project["refs"]

    @property
    def revision(self):
        return self.receipt["revision"]

    def video(self, variant):
        return self.directory/"videos"/(variant+".mp4")

    def cover(self, variant):
        return self.directory/"covers"/(variant+".png")


def read_sources(path):
    file = Path(path).resolve()
    if file.suffix.lower() in (".mov", ".mp4", ".mkv", ".webm"):
        raise StudioError("FLATTENED_SOURCE", "压平成片可用 M2 新增叠层。替换旧价、重排标识和移除旧字幕须回源",
                          editable=["new_overlays"], requires_source=["price", "logo", "baked_caption"])
    doc = parse(read_json(file, external=True), Manifest)
    paths = {}
    for key, entry in doc.assets.items():
        source = local(file.parent, entry.path)
        if not source.is_file() or source.stat().st_size > 48*1024*1024:
            raise StudioError("BAD_SOURCE", "素材缺失或过大", asset=key)
        paths[key] = check_file(file.parent, entry.path, entry.sha256)
    return doc, paths


def freeze(repo, doc, paths):
    updated = doc.model_copy(deep=True)
    for key, asset in updated.assets.items():
        extension = {"photo": "img", "logo": "png", "font": "ttf", "notice": "txt"}[asset.kind]
        asset.path = f"materials/{asset.sha256}.{extension}"
        dest = repo.path(asset.path)
        dest.parent.mkdir(exist_ok=True)
        if not dest.exists():
            with dest.open("xb") as f, paths[key].open("rb") as src:
                shutil.copyfileobj(src, f)
        check_file(repo.root, asset.path, asset.sha256)
    return updated


def paths(root, doc):
    return {k: check_file(root, a.path, a.sha256) for k, a in doc.assets.items()}


def segment(root, record):
    asset = parse(record["asset"], Asset)
    require(asset.kind == "clip", "引用了错误的片段类型")
    return check_file(root, asset.path, asset.sha256, asset.bytes)


def required_files():
    return ({"project.json", "plan.json", "frames.json", "verification.json", "segments.json",
             "index.html", "credits.txt"}
            | {f"videos/{v}.mp4" for v in VARIANTS} | {f"covers/{v}.png" for v in VARIANTS})


class CampaignRepository(Repository):
    def load(self, revision=None, chain=None):
        chain = self.chain() if chain is None else chain
        revision = self.head().revision if revision is None else revision
        if revision not in chain:
            raise StudioError("UNCOMMITTED_REVISION", "未提交的修订版", revision=revision)
        receipt, signature = chain[revision]
        require(receipt.get("format") == FORMAT, "需要 V2.1 广告工程", code="UNSUPPORTED_SCHEMA")
        dest = self.path("revisions/"+revision)
        return self.snapshot(dest, receipt, signature)

    def snapshot(self, dest, receipt, signature):
        revision = receipt["revision"]
        require(required_files() <= receipt["files"].keys(), "交付项不完整", revision=revision)
        for name, checksum in receipt["files"].items():
            check_file(dest, name, checksum)
        project = read_json(dest/"project.json")
        plan = read_json(dest/"plan.json")
        doc = parse(project["manifest"], Manifest)
        settings = parse(project["settings"], Settings)
        require(project["revision"] == revision and project["parent"] == receipt["parent"]
                and project["format"] == FORMAT and doc.project_id == receipt["project_id"]
                and project["engine"] == plan["engine"] and plan["base_receipt"] == receipt["parent_receipt"]
                and plan["manifest"] == digest(doc.model_dump())
                and plan["settings"] == settings.model_dump()
                and plan["plan_id"] == receipt["plan_id"] ==
                digest({k: v for k, v in plan.items() if k != "plan_id"}), "版本或计划身份不一致")
        paths(self.root, doc)
        refs = bindings(doc, settings, project["engine"])
        require(refs == project["refs"] == plan["refs"], "生产节点的依赖发生变化")
        segments = read_json(dest/"segments.json")["segments"]
        require(set(segments) == {refs[v][s] for v in VARIANTS for s in SHOTS}, "镜头引用不完整")
        for record in segments.values():
            segment(self.root, record)
        frames = read_json(dest/"frames.json")["variants"]
        require(set(frames) == set(VARIANTS) and all(len(f) == doc.total for f in frames.values()),
                "逐帧记录不一致")
        return CampaignSnapshot(dest, receipt, signature, project, doc, settings, segments, frames, plan)
