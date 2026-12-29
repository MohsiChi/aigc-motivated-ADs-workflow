"""Local staging library. Registering a file never authorizes a timeline edit."""
from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path

from ..media import Media
from ..models import StudioError, digest, require
from ..project import check_file, read_json, write_json
from .ingest import copy_source, identify
from .schema import AddOverlay, MediaItem, Source, parse


def staged(repo):
    file = repo.path("library.json")
    if not file.exists():
        return []
    data = read_json(file)
    require(isinstance(data.get("items"), list) and digest(data["items"]) == data.get("items_sha256"),
            "待用素材清单损坏", file="library.json")
    return [parse(MediaItem, row, "INTEGRITY_ERROR") for row in data["items"]]


def listing(repo, seq):
    result = []
    known = set()
    for item in seq.assets+staged(repo):
        if item.id in known:
            continue
        known.add(item.id)
        if item.use == "render":
            check_file(repo.root, item.path, item.sha256, item.bytes)
        result.append(dict(**item.model_dump(), registered=item not in seq.assets,
                           path=item.path if item.use == "render" else None))
    return dict(schema_version=1, assets=result)


def register(repo, path, asset_id, use, audio):
    filename = Path(path).resolve()
    source = parse(Source, dict(id=asset_id, path=filename.name, use=use, audio=audio))
    with repo.writer():
        chain = repo.chain()
        snap = repo.load(next(iter(chain)), chain)
        items = staged(repo)
        if any(a.id == asset_id for a in snap.record.creative.assets+items):
            raise StudioError("ASSET_EXISTS", "该素材 ID 已登记", asset=asset_id)
        item = identify(filename, source, Media.discover())
        if item.kind == "mock" and use == "render":
            raise StudioError("MOCK_SIDECAR", "Mock 记录只能用于参考", asset=asset_id)
        if use == "render":
            with tempfile.TemporaryDirectory(dir=repo.root, prefix="ingest-") as folder:
                copy_source(repo, Path(folder), filename, item)
        entries = [a.model_dump() for a in items+[item]]
        temp = repo.path(f"library-{uuid.uuid4().hex}.tmp")
        write_json(temp, dict(schema_version=1, items=entries, items_sha256=digest(entries)))
        os.replace(temp, repo.path("library.json"))
    return dict(schema_version=1, status="registered", head=snap.record.revision, asset=item.model_dump(),
                copied=item.use=="render", path=item.path if item.use=="render" else None)


def binding(repo, seq, request):
    if not isinstance(request, AddOverlay) or not request.layer.asset:
        return None
    key = request.layer.asset
    asset = next((a for a in seq.assets+staged(repo) if a.id == key), None)
    if not asset or asset.use != "render" or asset.kind != "image":
        raise StudioError("ASSET_USE", "图片叠层需要可入镜的静态素材", asset=key)
    check_file(repo.root, asset.path, asset.sha256, asset.bytes)
    return asset
