"""International carrier request validation. Do not trust UI defaults."""
from datetime import date
from decimal import Decimal
from typing import Annotated

import pycountry
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.core.time import beijing_today

Text = Annotated[str, StringConstraints(pattern=r"^[ -~]*$", max_length=100)]
Country = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
Weight = Annotated[Decimal, Field(gt=0, le=1000, decimal_places=3)]
Dimension = Annotated[int, Field(strict=True, gt=0, le=500)]


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _country(value):
    if not pycountry.countries.get(alpha_2=value):
        raise ValueError("请填写有效的两位国家代码")
    return value


class Contact(Form):
    name: Text = Field(min_length=1)
    company: Text = ""
    phone: Text = Field(min_length=5, max_length=35)
    email: Text = ""
    country: Country
    state: Text = ""
    city: Text = Field(min_length=1)
    postal_code: Text = Field(default="", max_length=15)
    address1: Text = Field(min_length=1)
    address2: Text = ""

    _check_country = field_validator("country")(_country)

    @model_validator(mode="after")
    def validate_address(self):
        if self.country in {"US", "CA"} and (len(self.state) != 2 or not self.postal_code):
            raise ValueError("美国和加拿大地址请填写两位州省代码及邮编")
        if self.email and ("@" not in self.email or " " in self.email):
            raise ValueError("请核对邮箱地址")
        return self


class Goods(Form):
    description: Text = Field(min_length=1)
    hs_code: str = Field(default="", pattern=r"^(?:[0-9]{6,12})?$")
    origin: Country
    quantity: int = Field(strict=True, gt=0, le=999999)
    unit_price: Decimal = Field(gt=0, max_digits=14, decimal_places=4)
    weight_kg: Weight
    _check_origin = field_validator("origin")(_country)


class ShipmentRequest(Form):
    auto_declare: bool = Field(default=False, strict=True)
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    previous_id: int | None = Field(default=None, gt=0)
    shipper: Contact
    recipient: Contact
    service: str
    ship_date: date
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    weight_kg: Weight
    length_cm: Dimension
    width_cm: Dimension
    height_cm: Dimension
    items: list[Goods] = Field(min_length=1, max_length=99)

    @model_validator(mode="after")
    def validate_package(self):
        if self.ship_date < beijing_today():
            raise ValueError("发货日期不能早于今天")
        if sum(row.weight_kg for row in self.items) > self.weight_kg:
            raise ValueError("商品净重合计超过包裹毛重")
        if not pycountry.currencies.get(alpha_3=self.currency):
            raise ValueError("请核对币种")
        if self.shipper.country != "CN" or self.recipient.country == "CN":
            raise ValueError("仅支持从中国大陆寄出的国际件")
        return self
