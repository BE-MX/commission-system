from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Id = Annotated[int, Field(gt=0, strict=True)]
Quantity = Annotated[int, Field(ge=0, le=2147483647, strict=True)]
Positive = Annotated[int, Field(gt=0, le=2147483647, strict=True)]
Key = Annotated[str, Field(min_length=1, max_length=64)]
Copies = Annotated[int, Field(ge=1, le=500, strict=True)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LotOperation(Input):
    request_key: Key
    warehouse_id: Id
    action: Literal["inbound_adjust", "outbound_adjust", "freeze", "unfreeze", "count", "print", "relocate", "inbound_arrival"]
    code: str | None = Field(None, min_length=1, max_length=102)
    sku_id: Id | None = None
    batch_no: str | None = Field(None, min_length=1, max_length=24)
    quantity: Quantity = 0
    expected_version: int | None = Field(None, ge=0)
    place_id: Id | None = None
    arrival_line_id: Id | None = None
    copies: Copies | None = None
    reason: str = Field("", max_length=500)

    @model_validator(mode="after")
    def validate_operation(self):
        if self.action == "inbound_arrival":
            if not self.arrival_line_id:
                raise ValueError("请选择到货单行")
        elif not self.code and not (self.sku_id and self.batch_no):
            raise ValueError("请扫描标签或选择产品和批次")
        if self.action in {"inbound_adjust", "outbound_adjust", "freeze", "unfreeze", "inbound_arrival"} and not self.quantity:
            raise ValueError("数量必须大于零")
        if self.action in {"outbound_adjust", "freeze", "unfreeze", "count"} and not self.reason:
            raise ValueError("请填写操作原因")
        if self.action == "count" and self.expected_version is None:
            raise ValueError("请刷新批次后再提交盘点")
        if self.action == "relocate" and not self.place_id:
            raise ValueError("请选择新仓位")
        if self.action == "print" and self.copies is None:
            raise ValueError("请填写打印张数")
        if self.copies and self.action not in {"print", "inbound_adjust", "inbound_arrival"}:
            raise ValueError("此操作不能同时打印")
        return self


class OpeningLine(Input):
    sku_id: Id
    batch_no: str | None = Field(None, max_length=24)
    quantity: Quantity
    place_id: Id


class Cutover(Input):
    request_key: Key
    warehouse_id: Id
    expected_version: int = Field(ge=1)
    rows: list[OpeningLine] = Field(max_length=30000)
    void_queued_legacy_jobs: bool = False
    counted_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class OpeningFreeze(Input):
    warehouse_id: Id
    expected_version: int = Field(ge=1)
    freeze: bool = Field(strict=True)


class Undo(Input):
    request_key: Key
    warehouse_id: Id
    document_id: Id


class PickInput(Input):
    request_id: Key
    code: str = Field(min_length=1, max_length=102)
    invoice_item_id: Id
    quantity: Positive


class ArrivalLine(Input):
    line_id: Id
    sku_id: Id
    batch_no: str = Field(min_length=1, max_length=24)
    quantity: Positive
    production_item_id: Id | None = None


class ConfirmArrival(Input):
    warehouse_id: Id
    version: int = Field(ge=1)
    lines: list[ArrivalLine] = Field(min_length=1, max_length=250)


class OutboundScan(Input):
    warehouse_id: Id
    qr: str = Field(min_length=1, max_length=200)


class OutboundPreview(OutboundScan):
    invoice_item_id: Id | None = None
    code: str = Field(min_length=1, max_length=102)


class OutboundPick(OutboundScan):
    pick: PickInput


class OutboundUndo(OutboundScan):
    pick_id: Id
