"""Measure committed price saves under the real barrier on test-owned MySQL."""
from time import perf_counter

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.portal import customer_price_service
from app.portal.models import CatalogGrant, CatalogItem, CatalogPriceChange, CustomerAccess
from app.portal.schemas import CustomerPricesInput


@pytest.mark.parametrize("count", [550, 5000])
def test_bulk_price_save_holds_authority_through_commit(trade, count, record_property):
    engine = trade.engine
    with Session(engine) as db:
        access = db.get(CustomerAccess, trade.access_id)
        seed = db.scalar(select(CatalogItem).where(CatalogItem.public_id == trade.item_id))
        attrs = {column.name: getattr(seed, column.name) for column in CatalogItem.__table__.columns
                 if column.name not in {"id", "public_id", "sku_id", "created_at", "updated_at", "row_version"}}
        additions = [CatalogItem(**attrs, sku_id=f"benchmark-{index}") for index in range(count - 1)]
        db.add_all(additions)
        db.flush()
        db.add_all(CatalogGrant(access_id=access.id, catalog_item_id=item.id) for item in additions)
        identifier = access.public_id
        db.commit()
    with Session(engine) as db:
        view = customer_price_service.get_prices(db, trade.admin, identifier)
        db.commit()
    assert len(view["items"]) == count
    body = CustomerPricesInput(items=[
        {"item_id": row["id"], "unit_price": "31.0000", "basis_hash": row["basis_hash"]}
        for row in view["items"]
    ])
    lock_start = None
    selects = 0

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        nonlocal lock_start, selects
        if "ark_order_portal_auth_barriers" in statement and "FOR UPDATE" in statement:
            lock_start = perf_counter()
        if statement.lstrip().startswith("SELECT"):
            selects += 1

    event.listen(engine, "after_cursor_execute", observe)
    try:
        with Session(engine) as db:
            receipt = customer_price_service.update_prices(db, trade.admin, identifier, view["row_version"], body)
            db.commit()
            assert lock_start is not None
            hold_ms = round((perf_counter() - lock_start) * 1000)
    finally:
        event.remove(engine, "after_cursor_execute", observe)
    record_property("rows", count)
    record_property("authority_hold_ms", hold_ms)
    record_property("selects", selects)
    print(f"MySQL bulk prices: rows={count}, authority_hold_ms={hold_ms}, selects={selects}")
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(CatalogPriceChange)
                         .where(CatalogPriceChange.access_id == trade.access_id)) == count
        assert db.scalar(select(func.count()).select_from(CatalogGrant)
                         .where(CatalogGrant.access_id == trade.access_id, CatalogGrant.unit_price == 31)) == count
    assert receipt["changed_count"] == count and receipt["expired_quotes"] == 1
    assert selects <= 24
