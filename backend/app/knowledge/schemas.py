"""HTTP input schemas for the knowledge base."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class LibraryCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    category: Literal["company", "department", "personal"]
    description: str | None = Field(default=None, max_length=512)
    visibility: Literal["members", "all_readers"] = "members"


class LibraryUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    visibility: Literal["members", "all_readers"] | None = None


class MemberInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: int = Field(gt=0)
    role: Literal["viewer", "editor", "reviewer", "admin"]


class MembersReplace(BaseModel):
    model_config = ConfigDict(extra="forbid")
    members: list[MemberInput]


class DocumentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    title: str = Field(min_length=1, max_length=256)
    node_type: Literal["document", "folder"] = "document"
    parent_id: int | None = Field(default=None, gt=0)
    content: dict | None = None


class DocumentSave(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    title: str = Field(min_length=1, max_length=256)
    content: dict


class DisclosureOverrideInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    section_index: int = Field(ge=0)
    is_shareable: bool = False
    has_price_authority: bool = False
    aliases: list[str] | None = Field(default=None, max_length=20)
    valid_until: date | None = None
    applicability: str | None = Field(default=None, max_length=240)


class ReviewInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    remark: str | None = Field(default=None, max_length=512)
    confirm_cross_library_sources: bool = False
    approve_disclosures: bool = False
    disclosure_overrides: list[DisclosureOverrideInput] = Field(default_factory=list)


class SectionMetaUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    section_index: int = Field(ge=0)
    audience: Literal["internal", "customer_request", "redline"] | None = None
    aliases: list[str] | None = Field(default=None, max_length=20)
    en_text: str | None = Field(default=None, max_length=20000)
    is_en_verified: bool | None = None
    valid_from: date | None = None
    valid_until: date | None = None
    applicability: Any = None


class RevisionMetaUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    knowledge_type: str | None = Field(default=None, max_length=64)
    unit_kind: str | None = Field(default=None, max_length=32)
    applicability: Any = None
    authority_level: Literal["policy", "sop", "experience", "standard"] | None = None
    source_occurred_at: datetime | date | None = None
    review_due_at: datetime | date | None = None
    valid_from: date | None = None
    valid_until: date | None = None
    owner_user_id: int | None = Field(default=None, gt=0)
    sections: list[SectionMetaUpdateInput] | None = None


class DisclosureApproveInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    section_index: int | None = Field(default=None, ge=0)
    is_shareable: bool = False
    has_price_authority: bool = False
    aliases: list[str] | None = Field(default=None, max_length=20)
    valid_until: date | None = None
    applicability: str | None = Field(default=None, max_length=240)


class DisclosureReturnInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    return_note: str = Field(min_length=1, max_length=512)


class DisclosureBlockInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    return_note: str = Field(default="", max_length=512)


class DisclosureImportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WithdrawInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    reason: str = Field(min_length=1, max_length=512)


class RevertInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: int = Field(gt=0)


class TaintInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    reason: str = Field(min_length=1, max_length=512)


class UpdateItemCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    title: str = Field(min_length=1, max_length=256)
    content: str = Field(min_length=1, max_length=20000)
    document_id: int | None = Field(default=None, gt=0)


class UpdateItemHandle(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    handle_note: str | None = Field(default=None, max_length=512)

