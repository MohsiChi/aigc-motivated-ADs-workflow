"""Versioned, strict on-disk and request contracts. All image and frame bounds are half open."""
from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ID = Annotated[str, Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,63}$")]
RevisionID = Annotated[str, Field(pattern=r"^r[0-9]{4,10}$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Positive = Annotated[int, Field(gt=0)]
Box = Annotated[list[int], Field(min_length=4, max_length=4)]
Color = Annotated[list[Annotated[int, Field(ge=0, le=255)]], Field(min_length=3, max_length=3)]
Version = Annotated[int, Field(ge=1, le=1)]  # Literal[1] alone also accepts True.


def digest(value) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


class StudioError(Exception):
    """Stable SDK exception. The CLI serializes the same details without a traceback."""

    def __init__(self, code, message, *, exit_code=3, retryable=False, **details):
        super().__init__(message)
        self.code, self.exit_code = code, exit_code
        self.details, self.retryable = details, retryable

    def as_dict(self) -> dict:
        return dict(schema_version=1, status="rejected" if self.exit_code == 3 else "error",
                    code=self.code, message=str(self), retryable=self.retryable, details=self.details)


def require(ok, message, *, code="INTEGRITY_ERROR", **details):
    if not ok:
        raise StudioError(code, message, exit_code=4, **details)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")


class MoveRequest(Strict):
    schema_version: Version
    base_revision: RevisionID
    operation: Literal["move_layer_y"]
    scene_id: ID
    layer_id: ID
    expected_y: int
    requested_y: int
    resolution: Literal["nearest_safe", "reject"]

    @classmethod
    def parse(cls, value) -> MoveRequest:
        try:
            return cls.model_validate(value)
        except ValidationError as exc:
            raise StudioError("INVALID_REQUEST", "请求字段不符合 move_layer_y 契约", exit_code=2,
                              errors=exc.errors(include_input=False, include_url=False)) from exc


class Spec(Strict):
    width: Positive
    height: Positive
    fps: Annotated[list[Positive], Field(min_length=2, max_length=2)]
    codec: Literal["h264"] = "h264"
    pixel_format: Literal["yuv420p"] = "yuv420p"
    sar: Literal["1:1"] = "1:1"
    audio: Literal[False] = False
    transition: Literal["cut"] = "cut"

    @model_validator(mode="after")
    def even(self):
        if self.width % 2 or self.height % 2:
            raise ValueError("4:2:0 needs even dimensions")
        return self

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height

    @property
    def rate(self) -> str:
        return f"{self.fps[0]}/{self.fps[1]}"


class Asset(Strict):
    sha256: Digest
    bytes: Positive
    kind: Literal["plate", "clip", "card", "reference"]
    source: str
    use: Literal["render", "check"] = "render"

    @property
    def path(self) -> str:
        filename = {"plate": "plate.mkv", "clip": "clip.mp4",
                    "card": "card.png", "reference": "reference.png"}[self.kind]
        return f"objects/{self.sha256}/{filename}"


class Protected(Strict):
    id: ID
    box: Box
    clearance_px: Annotated[int, Field(ge=0)]
    # Relative to this scene. Repeated entries can constrain different time spans.
    start: int = Field(0, ge=0)
    end: Positive | None = None
    reference: Asset | None = None
    ink: Color | None = None


class Layer(Strict):
    id: ID
    x: int
    y: int
    width: Positive
    height: Positive
    editable_y: bool = False
    card: Asset
    ink: Color
    paper: Color
    glyph_box: Box
    text: str

    def bounds(self, y=None) -> list[int]:
        y = self.y if y is None else y
        return [self.x, y, self.x + self.width, y + self.height]


def inside(box, size):
    return 0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1]


class Scene(Strict):
    id: ID
    length: Positive
    locked: bool = True
    safe: Box
    plate: Asset
    layers: list[Layer] = Field(default_factory=list, max_length=1)
    protected: list[Protected] = Field(default_factory=list)

    def assets(self):
        yield self.plate
        for layer in self.layers:
            yield layer.card
        for region in self.protected:
            if region.reference:
                yield region.reference


class Budget(Strict):
    max_encode_frames: Annotated[int, Field(ge=0)]
    max_external_usd: Literal[0] = 0


class Project(Strict):
    project_id: ID
    title: str
    spec: Spec
    scenes: list[Scene] = Field(min_length=1)
    budget: Budget
    font_source: str
    font_sha256: Digest

    @model_validator(mode="after")
    def consistent(self):
        if len({s.id for s in self.scenes}) != len(self.scenes):
            raise ValueError("duplicate scene ID")
        for s in self.scenes:
            if not inside(s.safe, self.spec.size) or s.plate.kind != "plate" or s.plate.use != "render":
                raise ValueError("invalid scene bounds or plate")
            for layer in s.layers:
                if (not inside(layer.bounds(), self.spec.size) or
                        not inside(layer.glyph_box, (layer.width, layer.height)) or
                        layer.card.kind != "card" or layer.card.use != "render" or
                        layer.id in {p.id for p in s.protected}):
                    raise ValueError("invalid layer or glyph region")
            for p in s.protected:
                if (not inside(p.box, self.spec.size) or not p.start < (p.end or s.length) <= s.length
                        or (p.reference and (p.reference.kind != "reference" or p.reference.use != "check"))):
                    raise ValueError("invalid protected region")
        return self

    @property
    def total(self) -> int:
        return sum(s.length for s in self.scenes)

    def timeline(self):
        start = 0
        for scene in self.scenes:
            yield scene, start, start + scene.length
            start += scene.length


class Clip(Strict):
    file: Asset
    input_rgb_sha256: list[Digest]
    node_key: Digest


class Revision(Strict):
    schema_version: Version
    revision: RevisionID
    parent: RevisionID | None
    creative: Project
    clips: dict[ID, Clip]

    @model_validator(mode="after")
    def complete(self):
        if self.clips.keys() != {s.id for s in self.creative.scenes}:
            raise ValueError("clip IDs must match scenes")
        for scene in self.creative.scenes:
            clip = self.clips[scene.id]
            if (clip.file.kind != "clip" or clip.file.use != "render" or
                    len(clip.input_rgb_sha256) != scene.length):
                raise ValueError("clip does not cover scene")
        return self

    def assets(self):
        for scene in self.creative.scenes:
            yield from scene.assets()
            yield self.clips[scene.id].file


class Head(Strict):
    schema_version: Version
    revision: RevisionID
    receipt_sha256: Digest
