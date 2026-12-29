"""Versioned campaign input, state and deliberately narrow mutation contracts."""
from __future__ import annotations

import re
import unicodedata
from typing import Annotated, Literal, Union

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from app.core.word_rules import banned_terms

from ..models import Box, Digest, ID, RevisionID, Spec, Strict, StudioError, Version
from .drawing import SHOTS, SIZES, VARIANTS

Text = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$")]
Source = Annotated[str, Field(max_length=600, pattern=r"^(https://|local:)[^\s]+$")]
Color = Annotated[str, Field(pattern=r"^#[a-fA-F0-9]{6}$")]
Point = Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=2, max_length=2)]
Variant = Literal["A-v", "A-s", "B-v", "B-s", "C-v", "C-s"]
Offset = Annotated[int, Field(ge=-300, le=300)]
Frame = Annotated[int, Field(ge=0)]
FORMAT = "campaign/3"


class SourceFile(Strict):
    path: Annotated[str, Field(min_length=1, max_length=250)]
    sha256: Digest
    kind: Literal["logo", "photo", "font", "notice"]
    use: Literal["render", "reference_only", "notice"]
    credit: Text
    license: Source | Literal["OFL-1.1", "operator_owned"]
    source: Source


class BrandKit(Strict):
    id: ID
    logo: ID
    fonts: dict[Literal["latin", "copy"], ID]
    safe_px: int = Field(ge=1, le=100)
    clearance_px: int = Field(ge=1, le=80)
    background: Color
    paper: Color
    accent: Color
    highlight: Color


class Price(Strict):
    id: ID
    currency: Literal["USD"]
    amount: int = Field(ge=1, le=9999)
    effective: Annotated[str, Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")]
    source: Source
    approved: bool


class ProductFacts(Strict):
    sku: ID
    product: Text
    model: Text
    capacity: Text
    descriptor: Text
    category: Text
    source: Source
    approved_claims: list[Text] = Field(min_length=3, max_length=3)
    hooks: dict[Literal["A", "B", "C"], Text]
    headline: Text
    photo: ID
    outline: list[Point] = Field(min_length=3, max_length=2048)
    landmark: Box
    focus: Point
    review_scope: Literal["local_study"]
    approval: Literal["verified_public_records", "operator_confirmed"]
    prices: list[Price] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def unambiguous(self):
        if set(self.hooks) != set("ABC"):
            raise ValueError("three opening titles required")
        if (len({p.id for p in self.prices}) != len(self.prices)
                or len({p.effective for p in self.prices}) != len(self.prices)):
            raise ValueError("one unique price id and effective month per edition")
        copy = [self.product, self.model, self.capacity, self.descriptor, self.category,
                *self.approved_claims, *self.hooks.values(), self.headline]
        if any(not text.strip() for text in copy):
            raise ValueError("empty approved copy")
        # A literal outside the versioned price layer could survive an approved price change.
        price_text = re.compile(r"[$¥€£]|(?:USD|CNY|RMB|售价|现价|原价|价格|到手价)\s*[:=]?\s*\d|"
                                r"\d\s*(?:美元|元|USD|CNY|RMB|美金|块钱)", re.I)
        if any(price_text.search(unicodedata.normalize("NFKC", text)) for text in copy):
            raise StudioError("UNBOUND_PRICE", "请将标价从常驻文案移入版本化价格字段")
        hits = {term for text in copy for term in banned_terms(text)}
        if hits:
            raise StudioError("R6", "文案触发 V1 R6，须调整后重新确认", terms=sorted(hits))
        return self

    def price(self, price_id):
        hit = next((p for p in self.prices if p.id == price_id), None)
        if not hit or not hit.approved:
            raise StudioError("UNAPPROVED_PRICE", "未找到该版本的已核准价格", id=price_id)
        return hit


class Manifest(Strict):
    schema_version: Version
    project_id: ID
    template: Literal["workbench/1"]
    assets: dict[ID, SourceFile] = Field(min_length=4, max_length=32)
    brand: BrandKit
    facts: ProductFacts
    lengths: list[Annotated[int, Field(ge=3, le=375)]] = Field(min_length=3, max_length=3)
    price_id: ID
    covers: dict[Variant, Frame]

    @model_validator(mode="after")
    def linked(self):
        if set(self.covers) != set(VARIANTS) or max(self.covers.values()) >= self.total:
            raise ValueError("expected one cover frame in range per variant")
        self.facts.price(self.price_id)
        if len(self.brand.fonts) != 2:
            raise ValueError("missing typeface")
        for key, role in [(self.facts.photo, "photo"), (self.brand.logo, "logo"),
                          *[(k, "font") for k in self.brand.fonts.values()]]:
            asset = self.assets.get(key)
            if not asset or asset.kind != role or asset.use != "render":
                raise StudioError("UNAPPROVED_ASSET", "缺少该用途的获准素材", asset=key, kind=role)
        if any(a.use not in ("render", "notice") or (a.use == "notice") != (a.kind == "notice")
               for a in self.assets.values()):
            raise StudioError("UNAPPROVED_ASSET", "请从制作清单移除参考素材，保留可用素材和许可")
        return self

    @property
    def starts(self):
        return [0, self.lengths[0], sum(self.lengths[:2])]

    @property
    def total(self):
        return sum(self.lengths)

    def locate(self, frame):
        if type(frame) is not int or not 0 <= frame < self.total:
            raise StudioError("INVALID_FRAME", "帧号越界", frame=frame, frames=self.total)
        for start, length, shot in zip(self.starts, self.lengths, SHOTS):
            if frame < start + length:
                return shot, frame-start


class Settings(Strict):
    price_id: ID
    covers: dict[Variant, Frame]
    offsets: dict[Variant, Offset] = Field(default_factory=dict)
    square_exclusion: Box | None = None

    def options(self, variant, shot):
        if shot == "detail":
            return dict(offset=self.offsets.get(variant, 0))
        if shot == "offer":
            return dict(price=self.price_id, dock="center" if self.square_exclusion and variant.endswith("-s")
                        else "left")
        return {}


class Request(Strict):
    schema_version: Version
    base_revision: RevisionID
    max_encoded_frames: int = Field(ge=0, le=10000)


class MoveCaption(Request):
    operation: Literal["move_caption"]
    variant: Variant
    expected_offset: Offset
    offset: Offset


class SetPrice(Request):
    operation: Literal["change_price"]
    expected_price: ID
    price: ID


class ProtectLogo(Request):
    operation: Literal["protect_square_logo"]
    exclusion: Box


class PickCover(Request):
    operation: Literal["select_cover"]
    variant: Variant
    expected_frame: Frame
    frame: Frame


class Repair(Request):
    operation: Literal["repair_effect"]
    case_id: Digest
    approved_variants: list[Variant] = Field(min_length=1, max_length=6)


class Restore(Request):
    operation: Literal["restore"]
    revision: RevisionID


EDIT = TypeAdapter(Annotated[Union[MoveCaption, SetPrice, ProtectLogo, PickCover, Repair, Restore],
                             Field(discriminator="operation")])


def parse(data, kind=EDIT):
    try:
        return kind.validate_python(data, strict=True) if kind is EDIT else kind.model_validate(data)
    except ValidationError as exc:
        raise StudioError("INVALID_REQUEST" if kind is EDIT else "INVALID_CAMPAIGN",
                          "数据不符合广告工程契约", exit_code=2,
                          errors=exc.errors(include_input=False, include_url=False,
                                            include_context=False)[:12]) from exc


def spec(variant):
    w, h = SIZES[variant[-1]]
    return Spec(width=w, height=h, fps=[25, 1])
