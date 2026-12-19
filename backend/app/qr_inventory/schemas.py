"""Strict Pydantic v2 schemas for QR-label warehouse inventory."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PlaceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    warehouse_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=128)
    zone: str | None = Field(None, max_length=64)


# class SkuCardCreate(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     warehouse_id: int = Field(gt=0)
#     sku_id: int = Field(gt=0)
#     printer_name: str | None = Field(None, max_length=128)
#     protocol: Literal["TSPL", "ZPL"] = "TSPL"


# class InboundPrintRequest(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     warehouse_id: int = Field(gt=0)
#     sku_id: int = Field(gt=0)
#     quantity: int = Field(strict=True, gt=0, le=50000)
#     printer_name: str | None = Field(None, max_length=128)
#     protocol: Literal["TSPL", "ZPL"] = "TSPL"
#     remark: str | None = Field(None, max_length=500)


# class InboundConfirmRequest(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     warehouse_id: int = Field(gt=0)
#     place_code: str = Field(min_length=1, max_length=32)
#     label_codes: list[str] = Field(min_length=1, max_length=500)
#     idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9:_./-]+$")
#     remark: str | None = Field(None, max_length=500)


# class OutboundItem(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     code: str = Field(min_length=1, max_length=32)
#     quantity: int = Field(strict=True, gt=0, le=500000)


# class OutboundCommitRequest(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     warehouse_id: int = Field(gt=0)
#     order_ref: str | None = Field(None, max_length=64)
#     items: list[OutboundItem] = Field(min_length=1, max_length=500)
#     idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9:_./-]+$")
#     remark: str | None = Field(None, max_length=500)

#     @model_validator(mode="after")
#     def no_duplicate_codes(self):
#         seen = set()
#         for item in self.items:
#             key = normalize_code(item.code)
#             if key in seen:
#                 raise ValueError(f"出库清单包含重复标签：{key}")
#             seen.add(key)
#         return self


# class TransferItem(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     code: str = Field(min_length=1, max_length=32)
#     quantity: int | None = Field(None, strict=True, gt=0, le=500000)


# class TransferCommitRequest(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     target_place_code: str = Field(min_length=1, max_length=32)
#     items: list[TransferItem] = Field(min_length=1, max_length=500)
#     idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9:_./-]+$")
#     printer_name: str | None = Field(None, max_length=128)
#     protocol: Literal["TSPL", "ZPL"] = "TSPL"
#     remark: str | None = Field(None, max_length=500)

#     @model_validator(mode="after")
#     def no_duplicate_transfer_codes(self):
#         seen = set()
#         for item in self.items:
#             key = normalize_code(item.code)
#             if key in seen:
#                 raise ValueError(f"调库清单包含重复标签：{key}")
#             seen.add(key)
#         return self


# class ReprintRequest(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     old_code: str = Field(min_length=1, max_length=32)
#     reason: Literal["破损", "脱落", "字迹不清", "其他"] = "破损"
#     printer_name: str | None = Field(None, max_length=128)
#     protocol: Literal["TSPL", "ZPL"] = "TSPL"
#     remark: str | None = Field(None, max_length=500)


# class CountScanItem(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     code: str = Field(min_length=1, max_length=32)
#     quantity: int = Field(strict=True, gt=0, le=500000)


# class CountSubmitRequest(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     place_code: str = Field(min_length=1, max_length=32)
#     items: list[CountScanItem] = Field(default_factory=list, max_length=2000)
#     remark: str | None = Field(None, max_length=500)


# class CountDecisionRequest(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     approve: bool
#     idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9:_./-]+$")
#     remark: str | None = Field(None, max_length=500)


# class OpeningLine(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     place_code: str = Field(min_length=1, max_length=32)
#     sku_id: int = Field(gt=0)
#     quantity: int = Field(strict=True, gt=0, le=50000)


# class OpeningCommitRequest(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     warehouse_id: int = Field(gt=0)
#     lines: list[OpeningLine] = Field(min_length=1, max_length=200)
#     idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9:_./-]+$")
#     printer_name: str | None = Field(None, max_length=128)
#     protocol: Literal["TSPL", "ZPL"] = "TSPL"
#     remark: str | None = Field(None, max_length=500)


# class GateVerifyRequest(BaseModel):
#     model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

#     code: str = Field(min_length=1, max_length=32)


CLAIM_TOKEN = r"^[A-Za-z0-9_-]{16,64}$"


class PrintAgentClaim(BaseModel):
    """Heartbeat plus job request sent by the warehouse print agent every poll. Identity comes from the token."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    printer_name: str | None = Field(None, max_length=128)
    printer_ready: bool
    printer_status: str | None = Field(None, max_length=200)
    agent_version: str | None = Field(None, max_length=32)


class PrintAgentJobHeartbeat(BaseModel):
    """Sent every few seconds while a job is printing, so a long batch is not mistaken for a lost one."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    claim_token: str = Field(pattern=CLAIM_TOKEN)


class PrintAgentResult(BaseModel):
    """delivered: Windows handed every byte to the printer. not_delivered: verified nothing printed.
    unknown: some labels may have printed (stuck mid-batch, queue unreadable, cancel failed)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    claim_token: str = Field(pattern=CLAIM_TOKEN)
    delivery: Literal["delivered", "not_delivered", "unknown"]
    error: str | None = Field(None, max_length=2000)


class PrintJobRetry(BaseModel):
    """What the person saw when pressing reprint; rejected if the job has moved on since."""

    model_config = ConfigDict(extra="forbid")

    expected_status: Literal["printed", "failed", "expired", "uncertain"]
    expected_attempt: int = Field(ge=0)
    confirm_duplicate: bool = False
