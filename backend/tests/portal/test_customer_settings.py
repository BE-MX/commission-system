from datetime import datetime
from decimal import Decimal
from uuid import uuid4
import pytest
from sqlalchemy import select
from pydantic import ValidationError
from test_catalog import priced_catalog, catalog, managed, portal_metadata, auth_context
from types import SimpleNamespace
from app.portal import customer_price_service as prices_service, customer_settings_service as service, pricing, product_traits
from app.portal.models import CatalogGrant, AuthorityBarrier
from app.portal.order_service import next_request_number
from app.portal.schemas import CustomerPricesInput, DeliveryProfileInput
from app.portal.errors import PortalError
from app.invoice.models import CustomerProfile


def prices(ctx, item, value="24.0000", *, confirmed=True):
    view = prices_service.get_prices(ctx.db, 1, ctx.access.public_id)
    row = next(row for row in view["items"] if row["id"] == item.public_id)
    return CustomerPricesInput(risk_confirmed=confirmed,
        items=[dict(item_id=item.public_id, unit_price=value, basis_hash=row["basis_hash"])])


def test_prices_default_to_standard_then_override_checkout_fingerprint(priced_catalog, monkeypatch):
    ctx, items, _ = priced_catalog
    before = pricing.resolve(ctx.db, ctx.access, items[0], "USD")
    result = prices_service.get_prices(ctx.db, 1, ctx.access.public_id)
    assert result["items"][0]["standard_price"] == "30.0000"
    assert result["items"][0]["weight"] == items[0].standard_json["weight"]
    assert result["items"][0]["unit_price"] is None
    assert set(result["items"][0]) >= {"grade", "color_type"}
    assert result["facets"]["models"] == sorted({item.display_name for item in items}, key=str.casefold)
    price_time = datetime(2026, 12, 4, 10)
    monkeypatch.setattr(prices_service, "beijing_now", lambda: price_time)
    prices_service.update_prices(ctx.db, 1, ctx.access.public_id, ctx.access.row_version, prices(ctx, items[0]))
    ctx.db.commit()
    after = pricing.resolve(ctx.db, ctx.access, items[0], "USD")
    assert after.amount == Decimal("24") and after.fingerprint != before.fingerprint
    assert pricing.resolve(ctx.db, ctx.access, items[1], "USD").amount == before.amount
    grant = ctx.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == items[0].id))
    assert grant.unit_price_set_at == price_time
    monkeypatch.setattr(prices_service, "beijing_now", lambda: datetime(2026, 12, 4, 11))
    version = ctx.access.row_version
    with pytest.raises(PortalError, match="没有需要保存"):
        prices_service.update_prices(ctx.db, 1, ctx.access.public_id, version, prices(ctx, items[0]))
    ctx.db.rollback()
    assert ctx.access.row_version == version
    assert grant.unit_price_set_at == price_time
    prices_service.update_prices(ctx.db, 1, ctx.access.public_id, ctx.access.row_version, prices(ctx, items[0], None))
    ctx.db.commit()
    assert pricing.resolve(ctx.db, ctx.access, items[0], "USD").amount == before.amount
    assert grant.unit_price_set_at is None


@pytest.mark.parametrize("model,grade", [("B3天才发帘（帘宽12“）", "B3"), ("B1 平型接发", "B1"), ("b1铁丝", "B1"),
    ("50%幅度天才发帘（帘宽24“）", "50%幅度"), ("Hair Glue", None), (None, None)])
def test_product_grade_from_internal_model(model, grade):
    assert product_traits.product_grade(model) == grade


class _Registered:
    def execute(self, _query):
        return SimpleNamespace(all=lambda: [("cookies cream", "balayage"), ("#P8/24", "solid")])


@pytest.mark.parametrize("color,kind", [("#1", "单色"), ("#1B", "单色"), ("#1006", "单色"), ("#P4/18", "P色"),
    ("#4T60", "T色"), ("#5AT62", "T色"), ("#2TP2/6", "TP色"), ("#5ATP9A/1001", "TP色"),
    ("Cookies Cream", "TP色"), ("#p8/24", "单色"), ("Rose Golden", "其他"), ("", "其他"), (None, "其他")])
def test_color_type_uses_price_matrix_registration_then_inference(color, kind):
    assert product_traits.ColorTypes(_Registered()).label(color) == kind


def test_filters_match_exact_length_weight_and_partial_color():
    row = SimpleNamespace(color_name="#4TP8/18", standard_json={"length": "18", "weight": "20g"})
    info = {"grade": "B3", "color_type": "TP色"}
    assert product_traits.matches(row, info, color="tp8", length="18", weight="20", grade="B3", color_type="TP色")
    assert not product_traits.matches(row, info, length="1")
    assert not product_traits.matches(row, info, weight="200g")
    assert not product_traits.matches(row, info, grade="B1")
    named = SimpleNamespace(display_name="Genius Weft", color_name="#1", standard_json={"length": "18"})
    assert product_traits.matches(named, info, models={"Genius Weft", "Tape In"}, length="18")
    assert not product_traits.matches(named, info, models={"Tape In"})
    assert not product_traits.matches(named, info, models={"Genius Weft"}, length="16")


@pytest.mark.parametrize("actor,version,status", [(2,1,404),(3,1,403),(1,0,409)])
def test_price_write_scope_permission_and_version(priced_catalog, actor, version, status):
    ctx, items, _ = priced_catalog
    with pytest.raises(PortalError) as caught:
        prices_service.update_prices(ctx.db, actor, ctx.access.public_id, version, prices(ctx, items[0]))
    assert caught.value.status == status
    ctx.db.rollback()
    assert ctx.db.scalar(select(CatalogGrant.unit_price).where(CatalogGrant.catalog_item_id == items[0].id)) is None


def test_price_batch_rejects_foreign_or_duplicate_before_any_change(priced_catalog):
    ctx, items, _ = priced_catalog
    for ids in ([items[0].public_id, str(uuid4())], [items[0].public_id]*2):
        with pytest.raises(PortalError):
            prices_service.update_prices(ctx.db, 1, ctx.access.public_id, 1,
                CustomerPricesInput(items=[dict(item_id=value, unit_price="20.0000", basis_hash="0" * 64) for value in ids]))
        ctx.db.rollback()
        assert all(row.unit_price is None for row in ctx.db.scalars(select(CatalogGrant)))


@pytest.mark.parametrize("value", ["0.0000", "-1.0000", "NaN", "1.00001", "100000000.0000"])
def test_customer_prices_reject_invalid_money(value):
    with pytest.raises(ValidationError):
        CustomerPricesInput(items=[dict(item_id=uuid4(), unit_price=value, basis_hash="0" * 64)])


def test_shared_address_scoped_admin_readback_and_version(managed):
    ctx = managed
    body = DeliveryProfileInput(delivery=dict(contact_name="Buyer", phone="12345", address_line1="Street", country_code="GB"))
    assert service.get_delivery(ctx.db, 1, ctx.access.public_id)["delivery"] is None
    result = service.update_delivery(ctx.db, 1, ctx.access.public_id, 1, body)
    ctx.db.commit()
    assert result["row_version"] == 2
    assert ctx.db.get(CustomerProfile, "1").delivery_json["country_code"] == "GB"
    with pytest.raises(PortalError) as caught:
        service.update_delivery(ctx.db, 1, ctx.access.public_id, 1, body)
    assert caught.value.code == "VERSION_CONFLICT"
    ctx.db.rollback()
    with pytest.raises(PortalError): service.get_delivery(ctx.db, 2, ctx.access.public_id)


def test_request_number_daily_sequence_and_rollback(auth_context):
    db = auth_context.db
    at = datetime(2026, 10, 28, 23, 59, 59)
    assert next_request_number(db, at) == "POR-20261028-01"
    db.commit()
    assert next_request_number(db, at) == "POR-20261028-02"
    db.rollback()
    assert next_request_number(db, at) == "POR-20261028-02"
    assert next_request_number(db, datetime(2026, 10, 29)) == "POR-20261029-01"
    counter = db.get(AuthorityBarrier, "order-no-20261028")
    counter.version = 99
    assert next_request_number(db, at) == "POR-20261028-100"
