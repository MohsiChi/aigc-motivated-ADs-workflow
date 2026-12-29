"""Sealed, editable exports. Rehydrate one approved snapshot without old deliverables."""
from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from ..media import Media
from ..models import StudioError, digest, require
from ..project import check_file, local, read_json, sha, write_json
from .constraints import artwork, preflight
from .drawing import SHOTS, VARIANTS
from .pixels import inspect_rgb
from .render import check_movies, verify_crop
from .repository import CampaignRepository, paths, segment
from .review import review
from .schema import FORMAT, spec


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = set()

    def handle_starttag(self, tag, attrs):
        for attr, value in attrs:
            if attr in ("href", "src", "poster"):
                self.references.add(value)


def _check_links(snap):
    parser = Links()
    parser.feed((snap.directory/"index.html").read_text("utf8"))
    require({f"videos/{v}.mp4" for v in VARIANTS} <= parser.references
            and {f"covers/{v}.png" for v in VARIANTS} <= parser.references,
            "审片页丢失视频或封面链接")
    for ref in parser.references:
        require(isinstance(ref, str) and ref in snap.receipt["files"] and local(snap.directory, ref).is_file(),
                "审片引用未随包交付", path=ref)
    return len(parser.references)


def verify_snapshot(root, snap, media, *, ocr_model=None):
    doc, settings = snap.doc, snap.settings
    art = artwork(doc, paths(root, doc))
    geometry = preflight(doc, art, settings)
    details = read_json(snap.directory/"verification.json")
    require(details["revision"] == snap.revision and snap.project["covers"] == details["covers"]
            and details["status"] == "verified", "验收记录与工程冲突")
    films, audited, prices, old = {}, {}, 0, 0
    recognizer = None
    if ocr_model:
        from .ocr import PriceReader
        recognizer = PriceReader(ocr_model)
    ocr = {}
    checked = check_movies(media, snap.directory, doc, snap.frames)
    for variant in VARIANTS:
        hashes = []
        for shot, length in zip(SHOTS, doc.lengths):
            key = snap.refs[variant][shot]
            record = snap.segments[key]
            if key not in audited:
                clip = segment(root, record)
                media.probe(clip, spec(variant), length)
                require(record["yuv"] == media.frame_hashes(clip, length), "获准镜头发生像素变化", shot=shot)
                report = inspect_rgb(media, clip, art, variant, shot, settings.options(variant, shot))
                audited[key] = report
                if shot == "offer" and recognizer:
                    from .render import still
                    # The deterministic price check above covers every frame. OCR is supplementary.
                    at = length//2
                    view = art.layout(variant, shot, at, **settings.options(variant, shot))
                    image = still(media, clip, variant, at)
                    read = recognizer.read(image, art.boxes(view)["amount"])
                    amount = str(doc.facts.price(settings.price_id).amount)
                    confirmed = read["status"] == "read" and read["text"] == amount
                    ocr[variant[-1]] = dict(**read, matches=confirmed, expected=amount,
                                            frame=at+doc.starts[-1])
            hashes.extend(record["yuv"])
            if shot == "offer":
                prices += audited[key]["measurements"]["price_ink"]
                old += sum(audited[key]["alternatives_visible"].values())
        require(hashes == snap.frames[variant], "成片轨迹与镜头摘要不一致", variant=variant)
        movie = snap.video(variant)
        _, probe = checked[variant]
        require(sha(movie) == details["videos"][variant]["sha256"], "成片摘要不一致")
        cover = snap.project["covers"][variant]
        require(all(cover[k] == value for k, value in geometry["covers"][variant].items())
                and cover["source_revision"] == snap.revision
                and hashes[cover["frame"]] == cover["frame_hash"]
                and cover["price_id"] == (settings.price_id if cover["shot"] == "offer" else None)
                and sha(snap.cover(variant)) == cover["sha256"], "封面来源记录错误", variant=variant)
        verify_crop(media, movie, variant, cover, snap.cover(variant))
        films[variant] = probe
    if recognizer:
        require(all(r["matches"] for r in ocr.values()), "OCR 未确认现行价格，请人审",
                code="OCR_REVIEW", readings=ocr)
    return dict(schema_version=1, status="verified", revision=snap.revision, project_id=doc.project_id,
                videos=films, decoded_frames=sum(p["frames"] for p in films.values()),
                covers_verified=len(films), referenced_price_frames=prices, other_price_hits=old,
                unique_shots=len(audited), links_checked=_check_links(snap), ocr=ocr or "disabled",
                human_review="pending", receipt=snap.receipt_hash)


def _materials(root, snap):
    files = list(paths(root, snap.doc).values())
    files.extend(segment(root, entry) for entry in snap.segments.values())
    return {p.relative_to(root).as_posix(): p for p in files}


def _copy(root, name, src):
    out = local(root, name)
    out.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as source, out.open("xb") as dest:
        shutil.copyfileobj(source, dest)


@contextlib.contextmanager
def _destination(source, destination):
    dest = Path(destination).resolve()
    if dest.is_relative_to(source) or dest.exists():
        raise StudioError("NOT_EMPTY", "交付目录须位于工程外且尚不存在", path=str(dest))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".studio-stage-") as tmp:
        stage = Path(tmp)/"payload"
        stage.mkdir()
        yield stage
        if dest.exists():
            raise StudioError("NOT_EMPTY", "交付目标已存在")
        os.rename(stage, dest)


def export(repo, snap, destination):
    with _destination(repo.root, destination) as stage:
        for name, src in _materials(repo.root, snap).items():
            _copy(stage, name, src)
        for name in [*snap.receipt["files"], "receipt.json"]:
            _copy(stage, name, local(snap.directory, name))
        (stage/"HANDOFF.txt").write_text(
            "打开 index.html 审片。videos 和 covers 分别为六条成片和六张封面。\n"
            "project.json 含已核对事实、素材和源帧。本包仅含当前机器核验版，人工审片状态另列。\n"
            "在安装 Studio 和完整 FFmpeg 的环境中，把下面的 PACK 替换为本目录。\n"
            "python -m app.studio campaign verify-export --source PACK\n"
            "python -m app.studio campaign branch --root PACK --destination NEW\n"
            "python -m app.studio campaign inspect --root NEW\n"
            "python -m app.studio campaign --help\n", encoding="utf8")
        files = {p.relative_to(stage).as_posix(): sha(p) for p in sorted(stage.rglob("*")) if p.is_file()}
        write_json(stage/"manifest.json", dict(schema_version=1, format=FORMAT, revision=snap.revision,
                                               receipt=snap.receipt_hash, files=files,
                                               movies=len(VARIANTS), covers=len(VARIANTS)))
        result = verify_export(stage)
    return {**result, "destination": str(destination), "review": "index.html"}


def _read_bundle(root):
    index = read_json(local(root, "manifest.json"))
    require(index.get("format") == FORMAT and index.get("covers") == index.get("movies") == 6
            and isinstance(index.get("files"), dict), "不支持的交付清单")
    actual = set()
    for directory, dirs, files in os.walk(root):
        folder = Path(directory)
        for entry in [*dirs, *files]:
            name = (folder/entry).relative_to(root).as_posix()
            local(root, name)
            if entry in files:
                actual.add(name)
    require(actual == {*index["files"], "manifest.json"}, "实际文件与交付清单不一致")
    for name, checksum in index["files"].items():
        check_file(root, name, checksum)
    receipt = read_json(check_file(root, "receipt.json", index["receipt"]))
    require(receipt["revision"] == index["revision"] and receipt["format"] == FORMAT,
            "交付收据不匹配")
    snap = CampaignRepository(root).snapshot(root, receipt, index["receipt"])
    require(actual == {*receipt["files"], *_materials(root, snap), "manifest.json", "receipt.json",
                       "HANDOFF.txt"}, "交付包含未引用文件或缺少必要文件")
    return snap


def verify_export(source, *, ocr_model=None):
    root = Path(source).resolve()
    snap = _read_bundle(root)
    return verify_snapshot(root, snap, Media.discover(), ocr_model=ocr_model)


def branch(repo, destination, revision=None):
    """Create a writable project with one verified root and no dependence on its parent directory."""
    if repo.path("HEAD").exists():
        snap = repo.load(revision)
    else:
        snap = _read_bundle(repo.root)
        if revision is not None and revision != snap.revision:
            raise StudioError("UNCOMMITTED_REVISION", "交付包只包含导出的核验版本")
    with _destination(repo.root, destination) as stage:
        fresh = CampaignRepository(stage)
        with fresh.writer(initialize=True), fresh.build() as build:
            for name, src in _materials(repo.root, snap).items():
                _copy(stage, name, src)
            updated = {"plan.json", "project.json", "verification.json", "index.html"}
            for name in set(snap.receipt["files"])-updated:
                _copy(build, name, local(snap.directory, name))
            plan = dict(snap.plan, operation="branch", request=None, base_receipt=None, render={},
                        lineage=snap.receipt_hash, changed={}, remux=[], covers=[], restore_from_approved=[],
                        protected={v: [[0, snap.doc.total]] for v in VARIANTS},
                        reuse=sorted(snap.segments), budget=dict(encoded_frames=0, provider_calls=0, usd=0))
            plan.pop("plan_id")
            plan["plan_id"] = digest(plan)
            project = dict(snap.project, parent=None)
            result = read_json(snap.directory/"verification.json")
            counts = {k: 0 for k in result["counts"]}
            counts.update(copied_movies=len(VARIANTS), reused_references=len(VARIANTS)*len(SHOTS),
                          protected_frames=snap.doc.total*len(VARIANTS))
            result.update(counts=counts, seconds={})
            write_json(build/"project.json", project)
            write_json(build/"verification.json", result)
            write_json(build/"plan.json", plan)
            review(build, snap.doc, snap.settings, snap.revision, plan, result)
            fresh.publish(build, dict(schema_version=1, format=FORMAT, project_id=snap.doc.project_id,
                                      revision=snap.revision, parent=None, parent_receipt=None,
                                      plan_id=plan["plan_id"], counts=counts, seconds={},
                                      run_id=build.parent.name))
            status = verify_snapshot(stage, fresh.load(), Media.discover())
    return dict(**status, destination=str(destination), origin=snap.receipt_hash)
