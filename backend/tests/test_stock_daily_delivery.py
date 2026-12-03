from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.stock import daily_report_service, scheduler
from app.stock.models import StockDailyReport
from app.stock.router import push_daily_report_endpoint


@pytest.fixture
def report_db():
    engine = create_engine("sqlite:///:memory:")
    StockDailyReport.__table__.create(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def test_manual_and_scheduled_push_share_sent_state(report_db, monkeypatch):
    target = date(2026, 11, 28)
    other_date = date(2026, 11, 29)
    deliveries = []
    monkeypatch.setattr(scheduler.service, "query_all_sku_status", lambda db: [])
    monkeypatch.setattr(
        daily_report_service, "push_daily_report",
        lambda db, day, shortage, warning, summary: deliveries.append((day, summary)),
    )

    scheduler.generate_stock_daily_report_sync(report_db, target, push_dingtalk=True)
    with pytest.raises(HTTPException) as repeated:
        push_daily_report_endpoint(target, report_db, {})
    assert repeated.value.status_code == 409
    assert str(target) in repeated.value.detail

    scheduler.generate_stock_daily_report_sync(report_db, other_date, push_dingtalk=False)
    reply = push_daily_report_endpoint(other_date, report_db, {})
    assert reply["data"] == {"report_date": str(other_date), "dingtalk_sent": True}
    scheduler.generate_stock_daily_report_sync(report_db, other_date, push_dingtalk=True)

    assert [day for day, _ in deliveries] == [target, other_date]
    assert daily_report_service.get_daily_report(report_db, target)["sent_at"]
    assert daily_report_service.get_daily_report(report_db, other_date)["sent_at"]


def test_delivery_error_leaves_date_available_for_retry(report_db, monkeypatch):
    target = date(2026, 11, 30)
    daily_report_service.upsert_daily_report(report_db, target, [], [], {})

    def fail(*args):
        raise RuntimeError("mock notification failure")

    monkeypatch.setattr(daily_report_service, "push_daily_report", fail)
    with pytest.raises(RuntimeError, match="mock notification failure"):
        daily_report_service.push_daily_report_once(report_db, target)
    assert daily_report_service.get_daily_report(report_db, target)["dingtalk_sent"] is False

    monkeypatch.setattr(daily_report_service, "push_daily_report", lambda *args: None)
    assert daily_report_service.push_daily_report_once(report_db, target) is True
    assert daily_report_service.push_daily_report_once(report_db, target) is False
