"""Timeline documents share the Studio envelope and receipt store with M1.

File declarations exist only at ingest. A sealed sequence has no external paths.
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, ValidationError, model_validator

from ..models import (ID, Asset, Box, Budget, Clip, Color, Digest, MoveRequest, Positive,
                      RevisionID, Spec, Strict, StudioError, Version, inside)

SCHEMA = "timeline/2"
Point = Annotated[list[Annotated[float, Field(allow_inf_nan=False)]], Field(min_length=2, max_length=2)]
Span = Annotated[list[int], Field(min_length=2, max_length=2)]
Size = Annotated[int, Field(ge=1, le=8192)]
Text = Annotated[str, Field(min_length=1, max_length=512)]


def parse(model, value, code="INVALID_REQUEST"):
    try:
        return model.model_validate(value)
    except ValidationError as exc:
        raise StudioError(code, f"{model.__name__} 字段或约束不符", exit_code=2,
                          reason=str(exc)[:1000]) from exc


def unique(items, label):
    if len({a.id for a in items}) != len(items):
        raise ValueError(f"duplicate {label} ID")


class Canvas(Spec):
    transition: Literal["cut", "relay"] = "cut"

    @model_validator(mode="after")
    def usable(self):
        n, d = self.fps
        if not (16 <= self.width <= 8192 and 16 <= self.height <= 8192 and
                self.width*self.height <= 12_000_000 and 1 <= n/d <= 120 and n <= 1_000_000):
            raise ValueError("canvas size or frame rate out of range")
        return self


class Source(Strict):
    id: ID
    path: Text
    use: Literal["render", "reference_only"]
    sha256: Digest | None = None
    audio: Literal["reject", "discard"] = "reject"


class MediaItem(Strict):
    id: ID
    kind: Literal["image", "video", "mock"]
    use: Literal["render", "reference_only"]
    source: str
    sha256: Digest
    bytes: Positive
    info: dict

    @property
    def path(self):
        ext = "mp4" if self.kind == "video" else "image"
        return f"objects/{self.sha256}/source.{ext}"


class Region(Strict):
    id: ID
    box: Box
    clearance_px: int = Field(0, ge=0)
    start: int = Field(0, ge=0)
    end: Positive | None = None


class Motion(Strict):
    # Offset, rotation in degrees and uniform scale, at the first and last visible frames.
    offset: Point = [0., 0.]
    angle: Point = [0., 0.]
    scale: Point = [1., 1.]

    @model_validator(mode="after")
    def sane(self):
        if not all(.1 <= n <= 8 for n in self.scale):
            raise ValueError("invalid scale")
        return self


class Rig(Strict):
    reference: Literal["target", "fitted", "perspective"] = "target"
    anchors: list[Point] = Field(min_length=3, max_length=24)
    contour: list[Point] = Field(min_length=3, max_length=128)
    color: Color
    # Centers of semi-transparent edge samples, in the original image's coordinates.
    edge: list[Point] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def disjoint(self):
        points = [tuple(p) for p in self.anchors+self.contour]
        if len(set(points)) != len(points):
            raise ValueError("use independent landmarks and held-out contour samples")
        return self


class Effect(Strict):
    id: ID
    kind: Literal["sway"] = "sway"
    amplitude_px: int = Field(ge=0, le=512)
    cycles: float = Field(default=1., gt=0., le=12.)
    editable: bool = False


class Overlay(Strict):
    id: ID
    kind: Literal["image", "caption"]
    x: int
    y: int
    width: Size | None = None
    height: Size | None = None
    start: int = Field(0, ge=0)
    end: Positive | None = None
    asset: ID | None = None
    text: Text | None = None
    font_size: int = Field(32, ge=8, le=512)
    ink: Color = [250, 248, 230]
    paper: Color = [12, 45, 55]
    editable_y: bool = False
    editable_text: bool = False
    motion: Motion | None = None
    effect: ID | None = None
    rig: Rig | None = None

    @model_validator(mode="after")
    def legal(self):
        if self.kind == "caption":
            if (not self.text or not self.text.strip() or self.asset or self.motion or self.effect
                    or self.rig or not self.width or not self.height):
                raise ValueError("captions need text and an explicit static box")
        elif (not self.asset or self.text is not None or self.editable_text
              or (self.width is None) != (self.height is None)):
            raise ValueError("image overlay needs an asset and both or neither dimensions")
        if self.editable_y and (self.motion or self.effect):
            raise ValueError("only static overlays support move_layer_y")
        if self.end is not None and self.end <= self.start:
            raise ValueError("empty visibility interval")
        return self

    def bounds(self, y=None):
        y = self.y if y is None else y
        return [self.x, y, self.x+self.width, y+self.height]


class Layer(Overlay):
    width: Size
    height: Size
    image: Asset
    font_sha256: Digest | None = None

    @model_validator(mode="after")
    def compiled(self):
        if self.image.kind != "card" or self.image.use != "render":
            raise ValueError("invalid overlay reference")
        if self.kind == "caption" and not self.font_sha256:
            raise ValueError("missing font digest")
        if self.rig and not all(0 <= x < self.width and 0 <= y < self.height
                                for x, y in self.rig.anchors+self.rig.contour+self.rig.edge):
            raise ValueError("rig points outside image")
        return self


class Shot(Strict):
    id: ID
    source: ID
    length: Positive
    first_frame: int = Field(0, ge=0)
    fit: Literal["contain", "cover"] = "contain"
    locked: bool = True
    safe: Box | None = None
    protected: list[Region] = Field(default_factory=list)
    layers: list[Overlay] = Field(default_factory=list, max_length=32)
    v1_scene_id: Positive | None = None

    @model_validator(mode="after")
    def ranges(self):
        unique(self.layers, "layer")
        for item in self.layers+self.protected:
            if not 0 <= item.start < (item.end or self.length) <= self.length:
                raise ValueError("visibility interval outside scene")
        if {p.id for p in self.protected} & {l.id for l in self.layers}:
            raise ValueError("protected IDs overlap layer IDs")
        return self


class Scene(Shot):
    layers: list[Layer]
    safe: Box
    plate: Asset

    @model_validator(mode="after")
    def normalized(self):
        if self.plate.kind != "plate" or self.plate.use != "render":
            raise ValueError("missing plate")
        return self


class Anchor(Strict):
    center: Point
    velocity: Point
    visible: Literal[True] = True


class Relay(Strict):
    id: ID
    kind: Literal["light_relay", "ribbon_relay"] = "light_relay"
    left: ID
    right: ID
    overlap: int = Field(ge=3)
    outgoing: Anchor
    incoming: Anchor
    speed_limit: float = Field(default=48., gt=0., le=500.)
    editable: bool = False


class Cut(Strict):
    title: Text
    spec: Canvas
    effects: list[Effect] = Field(default_factory=list)
    transitions: list[Relay] = Field(default_factory=list)
    expected_frames: Positive
    budget: Budget | None = None

    @property
    def total(self):
        return sum(s.length for s in self.scenes)-sum(t.overlap for t in self.transitions)

    def timeline(self):
        start = 0
        out = {t.left: t.overlap for t in self.transitions}
        for s in self.scenes:
            yield s, start, start+s.length
            start += s.length-out.get(s.id, 0)

    def validate_timeline(self):
        unique(self.scenes, "scene")
        unique(self.assets, "asset")
        unique(self.effects, "effect")
        unique(self.transitions, "transition")
        if self.total != self.expected_frames or self.total > 100_000:
            raise ValueError(f"expected {self.expected_frames} frames, timeline yields {self.total}")
        if bool(self.transitions) != (self.spec.transition == "relay"):
            raise ValueError("declare relay only on timelines with transitions")
        pairs = {(a.id, b.id) for a, b in zip(self.scenes, self.scenes[1:])}
        if len({t.left for t in self.transitions}) != len(self.transitions):
            raise ValueError("duplicate transition")
        for t in self.transitions:
            if (t.left, t.right) not in pairs:
                raise ValueError("transitions must join adjacent scenes")
        allowed = {a.id for a in self.assets if a.use == "render"}
        for s in self.scenes:
            if sum(t.overlap for t in self.transitions if s.id in (t.left, t.right)) > s.length:
                raise ValueError("overlapping handles exceed available frames")
            if s.source not in allowed or any(l.asset and l.asset not in allowed for l in s.layers):
                raise ValueError("missing material or reference_only used for rendering")
            if s.safe and not inside(s.safe, self.spec.size):
                raise ValueError("invalid safe area")
            if any(not inside(p.box, self.spec.size) for p in s.protected):
                raise ValueError("invalid protected area")
            if any(l.effect and l.effect not in {e.id for e in self.effects} for l in s.layers):
                raise ValueError("unknown shared effect")
        return self


class Manifest(Cut):
    overlay_scenes: list[ID] = Field(default_factory=list)
    schema_version: Version
    assets: list[Source] = Field(min_length=1, max_length=256)
    scenes: list[Shot] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def valid(self):
        if not set(self.overlay_scenes) <= {s.id for s in self.scenes if not s.locked}:
            raise ValueError("additional overlays require explicit unlocked scenes")
        return self.validate_timeline()


class Sequence(Cut):
    project_id: ID
    assets: list[MediaItem] = Field(min_length=1)
    scenes: list[Scene] = Field(min_length=1)
    budget: Budget
    origin: dict

    @model_validator(mode="after")
    def valid(self):
        return self.validate_timeline()


class SequenceRevision(Strict):
    schema_version: Version
    format: Literal["timeline/2"] = SCHEMA
    revision: RevisionID
    parent: RevisionID | None
    creative: Sequence
    clips: dict[str, Clip]

    @model_validator(mode="after")
    def coverage(self):
        from .timing import segments

        parts = segments(self.creative)
        if set(self.clips) != {p.key for p in parts}:
            raise ValueError("segment coverage differs from timeline")
        for p in parts:
            clip = self.clips[p.key]
            if (clip.file.kind != "clip" or clip.file.use != "render"
                    or len(clip.input_rgb_sha256) != p.end-p.start):
                raise ValueError("invalid encoded segment")
        return self

    def assets(self):
        yield from (a for a in self.creative.assets if a.use == "render")
        for s in self.creative.scenes:
            yield s.plate
            yield from (l.image for l in s.layers)
        yield from (c.file for c in self.clips.values())


class Edit(Strict):
    schema_version: Version
    base_revision: RevisionID


class TextEdit(Edit):
    operation: Literal["replace_text"]
    scene_id: ID
    layer_id: ID
    expected_text: Text
    text: Text


class SwayEdit(Edit):
    operation: Literal["set_effect"]
    effect_id: ID
    expected_px: int
    amplitude_px: int = Field(ge=0, le=512)
    scope: Literal["shared", "local"]
    authorized_scenes: list[ID] = Field(min_length=1)


class AnchorEdit(Edit):
    operation: Literal["move_anchor"]
    transition_id: ID
    side: Literal["outgoing", "incoming"]
    expected_center: Point
    center: Point


class AddOverlay(Edit):
    operation: Literal["add_overlay"]
    scene_id: ID
    layer: Overlay


class Restore(Edit):
    operation: Literal["restore"]
    target_revision: RevisionID


EDITS = {"move_layer_y": MoveRequest, "replace_text": TextEdit, "set_effect": SwayEdit,
         "move_anchor": AnchorEdit, "add_overlay": AddOverlay, "restore": Restore}


def edit(value):
    if isinstance(value, (Edit, MoveRequest)):
        value = value.model_dump()
    op = value.get("operation") if isinstance(value, dict) else None
    if not isinstance(op, str) or op not in EDITS:
        raise StudioError("INVALID_REQUEST", "未知操作", exit_code=2, supported=list(EDITS))
    return parse(EDITS[op], value)
