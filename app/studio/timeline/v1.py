"""Read-only adapter from TaskRecord, a 00..06 export or a portable snapshot.

V1 strings such as clip_path are hints only. Only names explicitly approved in the
mapping are opened as media. Import does not instantiate a worker, Settings or SQLite.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from app.core.models import Storyboard, TaskRecord
from app.core.word_rules import banned_terms

from ..models import ID, Box, Budget, Positive, Strict, StudioError, Version
from ..project import local, sha
from .ingest import document, scan
from .schema import Canvas, Effect, Manifest, Overlay, Region, Relay, Source, parse
from .timing import SAMPLE_RULE, durations


class Binding(Strict):
    scene_id: Positive | None = None  # omitted only for a flattened track
    source: ID
    content: Literal["clean", "baked", "unknown"]
    first_frame: int = Field(0, ge=0)
    fit: Literal["contain", "cover"] = "contain"
    safe: Box | None = None
    locked: bool = True
    layers: list[Overlay] = Field(default_factory=list)
    protected: list[Region] = Field(default_factory=list)


class Mapping(Strict):
    schema_version: Version
    spec: Canvas
    assets: list[Source]
    bindings: list[Binding]
    overlay_scenes: list[ID] = Field(default_factory=list)
    transitions: list[Relay] = Field(default_factory=list)
    effects: list[Effect] = Field(default_factory=list)
    expected_frames: Positive
    budget: Budget | None = None


def _read(path):
    """Retain information from export bundles without treating artifacts_index as artifacts."""
    if path.is_dir() or path.name == "00_task.json":
        folder = path if path.is_dir() else path.parent
        meta = document(local(folder, "00_task.json"))
        info = dict(id=meta.get("task_id"), status=meta.get("status"), error=meta.get("error"),
                    topic=meta.get("topic", "V1"), warnings=meta.get("warnings", []))
        art = dict(scene_states=meta.get("scene_states", {}))
        for key, name in (("storyboard", "01_script/storyboard.json"), ("prompts", "02_prompts/prompts.json"),
                          ("review_report", "05_review/review_report.json")):
            file = local(folder, name)
            if file.exists():
                art[key] = document(file)
        info["artifacts"] = art
        return info, local(folder, "00_task.json"), None
    raw = document(path)
    embedded = None
    if "task" in raw:
        if type(raw.get("schema_version")) is not int or raw["schema_version"] != 1:
            raise StudioError("UNSUPPORTED_SCHEMA", "不支持的 V1 交接清单版本", exit_code=2)
        embedded, raw = raw.get("mapping"), raw["task"]
    try:
        return TaskRecord.model_validate(raw).model_dump(), path, embedded
    except ValidationError as exc:
        raise StudioError("INVALID_V1", "需要包含 artifacts 的 TaskRecord 快照", exit_code=2,
                          reason=str(exc)[:400]) from exc


def _gate(info, art, scenes):
    blockers, findings = [], []
    report = art.get("review_report") or {}
    for v in report.get("verdicts", []):
        for finding in v.get("findings", []):
            entry = dict(scene_id=v.get("scene_id"), original=finding)
            findings.append(entry)
            if finding.get("severity") == "BLOCKER" or finding.get("rule_id") == "R6":
                blockers.append(entry)
        for reason in v.get("reasons", []):
            if str(reason).strip().startswith("R6"):
                blockers.append(dict(scene_id=v.get("scene_id"), rule_id="R6", reason=reason))
    prompts = (art.get("prompts") or {}).get("prompts", [])
    texts = [(s.scene_id, "narration", s.narration) for s in scenes]
    texts += [(p.get("scene_id"), k, p.get(k, "")) for p in prompts for k in ("image_prompt", "video_prompt")]
    for sid, field, text in texts:
        hits = banned_terms(text or "")
        if hits:
            blockers.append(dict(scene_id=sid, rule_id="R6", severity="BLOCKER", field=field,
                                 owner="script" if field == "narration" else "prompt", hits=hits))
    for sid, status in (art.get("scene_states") or {}).items():
        if status == "BLOCKED":
            blockers.append(dict(scene_id=sid, reason="BLOCKED"))
    if info.get("status") != "SUCCEEDED" or info.get("error"):
        blockers.append(dict(status=info.get("status"), reason=info.get("error") or "任务未成功"))
    approved = {v.get("scene_id") for v in report.get("verdicts", []) if v.get("passed") is True}
    complete = (bool(scenes) and report.get("passed_all") is True and
                approved == {s.scene_id for s in scenes} and not findings)
    return dict(v1_gate="blocked" if blockers else "passed" if complete else "unknown",
                blockers=blockers, findings=findings, rules_version=report.get("rules_version"))


def _bind(data, scenes, info):
    bindings = {b.scene_id: b for b in data.bindings}
    ids = [s.scene_id for s in scenes] or [None]
    if set(bindings) != set(ids) or len(data.bindings) != len(ids):
        raise StudioError("INVALID_MAPPING", "映射必须逐一对应有序分镜，压平轨道只接受一个无 ID 映射",
                          expected_ids=ids)
    lengths = durations([s.duration_s for s in scenes], data.spec.fps) if scenes else [data.expected_frames]
    rows = []
    for i, (sid, length) in enumerate(zip(ids, lengths)):
        binding = bindings[sid]
        if not scenes and binding.content != "baked":
            raise StudioError("FLATTENED_TRACK", "仅剩成片时必须标记为 baked，不可声称有原始图层")
        desc = binding.model_dump(exclude={"scene_id", "content"})
        for layer in desc["layers"]:
            if layer.get("text") == "$narration":
                if not scenes or binding.content != "clean":
                    raise StudioError("BAKED_CAPTION", "不能在烘焙或未知素材上自动重复旁白", scene=sid)
                layer["text"] = scenes[i].narration
        rows.append(dict(id=f"s{sid}" if sid is not None else "flat", v1_scene_id=sid, length=length, **desc))
    raw = data.model_dump(exclude={"bindings"})
    return parse(Manifest, dict(**raw, title=info["topic"] or "V1", scenes=rows), "INVALID_MAPPING")


def _prepare(path, mapping, tools):
    path = Path(path).resolve()
    info, meta, embedded = _read(path)
    art = info["artifacts"]
    story = art.get("storyboard")
    scenes = Storyboard.model_validate(story).scenes if story else []
    ids = [s.scene_id for s in scenes]
    if len(ids) != len(set(ids)):
        raise StudioError("INVALID_V1", "V1 分镜 ID 重复", exit_code=2)
    clips = (art.get("generation") or {}).get("clips", [])
    hints = []
    for c in clips:
        for key in ("keyframe_path", "clip_path"):
            name = Path(str(c.get(key, "")).replace("\\", "/")).name
            if name:
                hints.append(dict(scene_id=c.get("scene_id"), field=key, filename=name,
                                  classification="mock_candidate" if name.endswith(".json") else "unverified"))
    if not scenes and (path.is_dir() or path.name == "00_task.json"):
        if local(meta.parent, "06_final/final.mp4").is_file():
            hints.append(dict(field="final_video_path", filename="06_final/final.mp4", classification="baked"))
    report = dict(importer="v1", task_id=info["id"], task_status=info.get("status"),
                  original_error=info.get("error"), warnings=info.get("warnings"), task_sha256=sha(meta),
                  track="storyboard" if scenes else "flattened", scene_order=ids, hints=hints,
                  rounding=SAMPLE_RULE if scenes else None, **_gate(info, art, scenes))
    if report["blockers"] or not (mapping or embedded):
        return None, dict(schema_version=1, status="blocked" if report["blockers"] else "needs_mapping",
                          missing=[] if report["blockers"] else ["explicit_asset_mapping"],
                          editable_existing_layers=False, **report)
    location = Path(mapping).resolve() if mapping else meta
    data = parse(Mapping, document(location) if mapping else embedded, "INVALID_MAPPING")
    m = _bind(data, scenes, info)
    report["editability"] = [
        dict(scene_id=s.id, v1_scene_id=s.v1_scene_id, original=next(
            b.content for b in data.bindings if b.scene_id == s.v1_scene_id),
             original_layers="inseparable", new_overlays=[l.id for l in s.layers],
             editable=[l.id for l in s.layers if (l.editable_y or l.editable_text) and not s.locked])
        for s in m.scenes]
    report["timing"] = [dict(scene_id=s.id, frames=s.length, duration_s=scenes[i].duration_s if scenes else None)
                        for i, s in enumerate(m.scenes)]
    draft = scan(location, tools, manifest=m, origin=report)
    if not scenes and next(a for a in draft.items if a.id == m.scenes[0].source).kind != "video":
        raise StudioError("FLATTENED_TRACK", "压平轨道需要真实的 MP4")
    return draft, draft.report


def prepare(source, mapping, tools):
    try:
        return _prepare(source, mapping, tools)
    except (ValidationError, TypeError, AttributeError, ValueError, KeyError) as exc:
        raise StudioError("INVALID_V1", "V1 快照结构不完整", exit_code=2, reason=str(exc)[:400]) from exc
