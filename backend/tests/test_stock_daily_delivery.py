from datetime import date
from unittest.mock import AsyncMock, Mock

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

    def deliver(db, day, shortage, warning, summary):
        deliveries.append((day, summary))
        return True

    monkeypatch.setattr(daily_report_service, "push_daily_report", deliver)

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

    monkeypatch.setattr(daily_report_service, "push_daily_report", lambda *args: True)
    assert daily_report_service.push_daily_report_once(report_db, target) is True
    assert daily_report_service.push_daily_report_once(report_db, target) is False


@pytest.fixture
def notifier(monkeypatch):
    sender = Mock(send_to_users=AsyncMock())
    monkeypatch.setattr("app.dingtalk.work_notify.get_work_notifier", lambda: sender)
    monkeypatch.setattr("app.dingtalk.work_notify.worknotice_configured", lambda: True)
    monkeypatch.setattr("app.utils.shortlink.generate_short_link", lambda url: url)
    monkeypatch.setattr(daily_report_service, "get_stock_recipients", lambda db: ["fixture-recipient"])
    return sender


def test_rejected_summary_is_unsent_and_can_be_retried(report_db, monkeypatch, notifier):
    target = date(2026, 11, 30)
    monkeypatch.setattr(scheduler.service, "query_all_sku_status", lambda db: [])
    notifier.send_to_users.side_effect = [False, False, True]

    scheduler.generate_stock_daily_report_sync(report_db, target, push_dingtalk=True)
    with pytest.raises(HTTPException) as rejected:
        push_daily_report_endpoint(target, report_db, {})
    assert rejected.value.status_code == 502
    report = daily_report_service.get_daily_report(report_db, target)
    assert report["dingtalk_sent"] is False and report["sent_at"] is None

    reply = push_daily_report_endpoint(target, report_db, {})
    assert reply["data"]["dingtalk_sent"] is True
    assert notifier.send_to_users.await_count == 3
    assert daily_report_service.get_daily_report(report_db, target)["sent_at"]


@pytest.mark.parametrize("unavailable", ["no_recipients", "unconfigured"])
def test_push_does_not_mark_sent_without_recipients_or_agent(report_db, monkeypatch, notifier, unavailable):
    target = date(2026, 11, 30)
    daily_report_service.upsert_daily_report(report_db, target, [], [], {})
    if unavailable == "no_recipients":
        monkeypatch.setattr(daily_report_service, "get_stock_recipients", lambda db: [])
    else:
        monkeypatch.setattr("app.dingtalk.work_notify.worknotice_configured", lambda: False)

    with pytest.raises(HTTPException) as rejected:
        push_daily_report_endpoint(target, report_db, {})
    assert rejected.value.status_code == 502
    report = daily_report_service.get_daily_report(report_db, target)
    assert report["dingtalk_sent"] is False and report["sent_at"] is None
    notifier.send_to_users.assert_not_awaited()


def test_sent_summary_is_not_retried_when_optional_alerts_fail(report_db, notifier):
    target = date(2026, 11, 30)
    shortage = [{"product_name": f"SKU-{number}"} for number in range(3)]
    daily_report_service.upsert_daily_report(report_db, target, shortage, [], {"shortage_count": len(shortage)})
    notifier.send_to_users.side_effect = [True, False, RuntimeError("mock alert failure"), True]

    assert daily_report_service.push_daily_report_once(report_db, target) is True
    assert daily_report_service.push_daily_report_once(report_db, target) is False
    assert notifier.send_to_users.await_count == 4
