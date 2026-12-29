"""Content keys and impact analysis. A change is authorised *before* rendering."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..models import StudioError, digest
from ..project import sha
from . import drawing
from .constraints import intersects, preflight, within
from .drawing import SHOTS, VARIANTS
from .schema import (FORMAT, Manifest, MoveCaption, PickCover, ProtectLogo, Repair,
                     Restore, SetPrice, Settings, spec)


@dataclass
class Build:
    doc: Manifest
    settings: Settings
    art: drawing.Artwork
    plan: dict
    bank: dict
    geometry: dict
    case: dict | None


def engines(media):
    return dict(drawing=sha(Path(drawing.__file__)), profile="cut-25-709-crf14/1",
                tools=media.versions)


def bindings(doc, settings, engine):
    """Keys contain only used render inputs, never the full project or its history."""
    brand, facts = doc.brand, doc.facts
    common = dict(assets={name: doc.assets[name].sha256
                          for name in (facts.photo, brand.logo, *brand.fonts.values())},
                  palette=[brand.background, brand.paper, brand.accent, brand.highlight],
                  fonts=brand.fonts, title=[facts.product, facts.model], capacity=facts.capacity,
                  outline=facts.outline, engine=engine)
    common_hash = digest(common)
    result = {}
    for variant in VARIANTS:
        result[variant] = {}
        for shot, length in zip(SHOTS, doc.lengths):
            if shot == "open":
                letter = variant[0]
                inputs = dict(opening=letter, hook=facts.hooks[letter], category=facts.category,
                              descriptor=facts.descriptor, focus=facts.focus if letter == "B" else None)
            elif shot == "detail":
                inputs = dict(claims=facts.approved_claims, effect="workbench/light")
            else:
                inputs = dict(headline=facts.headline, descriptor=facts.descriptor,
                              price=facts.price(settings.price_id).model_dump())
            result[variant][shot] = digest(dict(common=common_hash, spec=spec(variant).model_dump(),
                                                shot=shot, length=length, inputs=inputs,
                                                options=settings.options(variant, shot)))
    return result


def _edit(settings, doc, art, req, target, case):
    after = settings.model_copy(deep=True)
    if isinstance(req, MoveCaption):
        old = settings.offsets.get(req.variant, 0)
        if old != req.expected_offset:
            raise StudioError("VALUE_CHANGED", "单版字幕当前偏移已变", actual=old)
        if req.offset:
            after.offsets[req.variant] = req.offset
        else:
            after.offsets.pop(req.variant, None)
    elif isinstance(req, SetPrice):
        if req.expected_price != settings.price_id:
            raise StudioError("VALUE_CHANGED", "生效的价格版本已变", actual=settings.price_id)
        doc.facts.price(req.price)
        after.price_id = req.price
    elif isinstance(req, PickCover):
        if req.expected_frame != settings.covers[req.variant]:
            raise StudioError("VALUE_CHANGED", "当前封面帧号已变", actual=settings.covers[req.variant])
        doc.locate(req.frame)
        after.covers[req.variant] = req.frame
    elif isinstance(req, ProtectLogo):
        shape = spec("A-s")
        if not within(req.exclusion, (0, 0, *shape.size)):
            raise StudioError("BAD_EXCLUSION", "遮挡框必须位于方形画布内")
        v = art.layout("A-s", "offer", 0, **settings.options("A-s", "offer"))
        if not intersects(art.boxes(v)["logo"], req.exclusion, doc.brand.clearance_px):
            raise StudioError("NO_CONFLICT", "此遮挡框未影响现有标识")
        after.square_exclusion = req.exclusion
    elif isinstance(req, Restore):
        after = target.settings
    elif isinstance(req, Repair):
        if (not case["affected"] or sorted(req.approved_variants) != sorted(case["affected"])
                or case["base_revision"] != req.base_revision):
            raise StudioError("APPROVAL_SCOPE", "需明确授权复原本次诊断命中的全部分支",
                              affected=case["affected"])
        return after
    else:
        raise StudioError("INVALID_REQUEST", "未支持该操作")
    if after == settings:
        raise StudioError("NO_CHANGE", "该请求未改变有效输入")
    return after


def make(doc, art, media, *, previous=None, req=None, target=None, case=None):
    engine = engines(media)
    bank = {}
    if previous:
        if req.base_revision != previous.revision:
            raise StudioError("STALE_PLAN", "请基于最新版本重新计划", head=previous.revision)
        if engine != previous.project["engine"]:
            raise StudioError("ENGINE_CHANGED", "渲染环境已变，不可在局部授权内重建所有镜头")
        settings = _edit(previous.settings, doc, art, req, target, case)
        if target:
            bank.update(target.segments)
        bank.update(previous.segments)
    else:
        settings = Settings(price_id=doc.price_id, covers=doc.covers.copy())
    geometry = preflight(doc, art, settings)
    refs = bindings(doc, settings, engine)
    changed, render, covers, nodes = {}, {}, [], {}
    protected = {}
    for variant, shots in refs.items():
        changed[variant], protected[variant] = [], []
        for (shot, key), length, start in zip(shots.items(), doc.lengths, doc.starts):
            nodes.setdefault(key, []).append(f"{variant}/{shot}")
            if key not in bank:
                render.setdefault(key, dict(variant=variant, shot=shot, frames=length))
            if not previous or previous.refs[variant][shot] != key:
                changed[variant].append(shot)
            else:
                protected[variant].append([start, start+length])
        source = geometry["covers"][variant]
        if (not previous or source["shot"] in changed[variant]
                or settings.covers[variant] != previous.settings.covers[variant]):
            covers.append(variant)
    changed = {v: shots for v, shots in changed.items() if shots}
    encoded = sum(n["frames"] for n in render.values())
    if req and encoded > req.max_encoded_frames:
        raise StudioError("BUDGET_EXCEEDED", "实际需要编码的帧数超过上限", required=encoded,
                          budget=req.max_encoded_frames)
    restored = sorted(case["affected"]) if case else []
    plan = dict(schema_version=1, format=FORMAT, project_id=doc.project_id,
                manifest=digest(doc.model_dump()), base_receipt=previous.receipt_hash if previous else None,
                request=req.model_dump() if req else None, operation=req.operation if req else "create",
                rules="workbench-guards/2", engine=engine, settings=settings.model_dump(),
                refs=refs, consumers=nodes, render=render, reuse=sorted(set(nodes) & set(bank)),
                changed=changed, remux=sorted(changed), covers=covers, protected=protected,
                restore_from_approved=restored, budget=dict(encoded_frames=encoded, provider_calls=0, usd=0))
    plan["plan_id"] = digest(plan)
    return Build(doc, settings, art, plan, bank, geometry, case)
