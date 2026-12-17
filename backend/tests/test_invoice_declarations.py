"""Exercise the real invoice, waybill and declaration routers on isolated SQLite."""
from datetime import datetime, timedelta, timezone
import importlib

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
from sqlalchemy import create_engine, inspect, select

from app.auth.models import ArkPermission, ArkRole, ArkUser
from app.core import time as clock
from app.core.config import get_settings
from app.invoice.models import Invoice
from app.invoice_shipping import declaration_poll, declarations, dhl_declaration, fedex_declaration, fedex_hs
from app.invoice_shipping.declaration_types import Result
from app.invoice_shipping.models import Declaration, DeclarationEvent, Shipment
from tests.test_invoice_shipping import draft, issue, shipping  # noqa: F401

URL = "/10/declarations"


def read(client, shipment_id=None):
    response = client.get(URL, params={"shipment_id": shipment_id} if shipment_id else None)
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    return response.json()["data"]["selected"]


def post(client, action, view, code=200, **extra):
    body = {key: view[key] for key in ("shipment_id", "revision")}
    if action != "refresh":
        body["form"] = view["form"]
    response = client.post(URL + "/" + action, json={**body, **extra})
    assert response.status_code == code, response.text
    if code == 200:
        return response.json()["data"]["selected"]


def prepare(shipping, monkeypatch, channel="DHL9610"):
    client, sessions, *_ = shipping
    with sessions() as db:
        invoice = db.get(Invoice, 10)
        invoice.express_channel = channel
        invoice.alibaba_order_no = "123456789012345"
        db.commit()
    settings = get_settings()
    for key, value in dict(
        SHIPPING_FEDEX_ACCOUNT="000000001", DHL_DPS_CONSUMER_CODE="fixture", DHL_DPS_KEY="fixture",
        FEDEX_DECLARATION_APP_ID="fixture", FEDEX_DECLARATION_APP_SECRET="fixture",
        FEDEX_DECLARATION_APP_KEY="fixture", FEDEX_DECLARATION_SENDER="样品公司",
        FEDEX_DECLARATION_SHIPPER_SCC="9" * 18, DHL_DPS_C_ENABLED=True, DHL_DPS_D_ENABLED=True,
        DHL_DPS_9610_ENABLED=True, FEDEX_DECLARATION_ENABLED=True,
    ).items():
        monkeypatch.setattr(settings, key, value)
    item = issue(client, draft(client))
    if channel.startswith("FEDEX"):
        def rules(settings, codes):
            assert codes == ["6704200000"]
            return {codes[0]: dict(
                hs_code=codes[0], name_cn="假发", restricted=False, unit1="035", unit1_name="千克",
                unit2="", unit2_name="", elements=[
                    dict(label=label, required=True, options=[])
                    for label in ("品牌类型", "出口享惠情况", "制作材料")])}
        monkeypatch.setattr(fedex_hs, "lookup_many", rules)
        with sessions() as db:
            db.get(Shipment, item["id"]).tracking_no = "123456789012"
            db.commit()
    view = read(client)
    form = view["form"]
    assert form["order_no"] == "123456789012345"
    line = form["items"][0]
    assert line["description"] == "Extensions" and line["quantity"] == 2
    assert line["unit_price"] == "5.0" and line["weight_kg"] == "0.04"
    line.update(name_cn="假发", hs_code="6704200000")
    if not view["manual"]:
        if view["carrier"] == "DHL":
            form["extra"].update(tradeName="样品公司", tradeCode="1234567890", tradeCoScc="1"*18)
            line["extra"]["gModel"] = "0|0|人发|16"
            if view["kind"] == "9610":
                form["extra"].update(ebpName="测试平台", ebpCode="无", freight="16")
            else:
                line["extra"]["goodsBrand"] = "无品牌"
                if view["kind"] == "D":
                    form["extra"].update(tradeAreaCode="USA", contrNo="CONTRACT-10")
                    line["extra"]["districtCode"] = "37169"
        else:
            line["extra"].update(model="0|2|人发", knockdownUnit="011", unitLegalFirst="035",
                                 qtyLegalFirst="0.04", htsCode="6704200000")
    return view


@pytest.mark.parametrize("channel,account", [("DHL普货", "123456789"), ("DHL报关", "123456789"), ("DHL9610", "987654321")])
def test_dhl_claim_and_submission_history(shipping, monkeypatch, channel, account):
    client, sessions, *_ = shipping
    assert read(client) is None
    view = prepare(shipping, monkeypatch, channel)
    saved = post(client, "save", view)
    assert saved["status"] == "draft" and read(client)["form"] == view["form"]
    post(client, "submit", view, 409)
    calls = []

    def submit(payload, settings):
        with sessions() as db:
            claim = db.get(Declaration, saved["shipment_id"])
            assert claim.status == "submitting"
        assert payload["account"] == account and payload["tracking_no"] == saved["tracking_no"]
        calls.append(payload["kind"])
        return Result("pending", "已受理", context={"request_id": "private"})

    monkeypatch.setattr(dhl_declaration, "submit", submit)
    pending = post(client, "submit", saved)
    assert pending["status"] == "pending" and pending["can_record"] and not pending["can_refresh"]
    assert account not in str(pending["account_label"]) and "private" not in str(pending)
    post(client, "save", pending, 409)
    post(client, "submit", pending, 409)
    post(client, "refresh", pending, 409)
    post(client, "manual", pending, 422, outcome="rejected", receipt="proof")
    post(client, "manual", pending, 409, outcome="recorded", receipt="proof",
         form={**pending["form"], "order_no": "wrong"})
    rejected = post(client, "manual", pending, outcome="rejected", receipt="proof", note="官网明确退回")
    rejected["form"]["items"][0]["name_cn"] = "人发制假发"
    second = post(client, "submit", rejected)
    assert len(calls) == 2
    finished = post(client, "manual", second, outcome="recorded", receipt="doc2", note="放行")
    assert finished["status"] == "recorded" and not finished["can_record"]
    post(client, "submit", finished, 409)
    with sessions() as db:
        history = db.scalars(select(DeclarationEvent).where(DeclarationEvent.status == "submitting")
                             .order_by(DeclarationEvent.version)).all()
        assert [r.snapshot["items"][0]["name_cn"] for r in history] == ["假发", "人发制假发"]


@pytest.mark.parametrize("channel", ["FEDEX9610", "FEDEX报关"])
def test_manual_never_submits(shipping, monkeypatch, channel):
    client = shipping[0]
    view = prepare(shipping, monkeypatch, channel)
    assert view["manual"] and view["can_record"] and not view["fields"]
    post(client, "submit", view, 409)
    post(client, "manual", view, 422, receipt=" ", outcome="recorded")
    if channel == "FEDEX9610":
        post(client, "manual", view, 422, receipt="A", outcome="recorded", form={**view["form"], "order_no": ""})
    recorded = post(client, "manual", view, receipt="confirmed", outcome="recorded")
    assert recorded["status"] == "recorded"
    post(client, "save", recorded, 409)


def test_dhl_d_channel_uses_its_own_switch_and_cannot_downgrade(shipping, monkeypatch):
    client, sessions, *_ = shipping
    view = prepare(shipping, monkeypatch, "DHL报关")
    assert view["kind"] == "D" and not view["manual"] and not view["can_record"]
    assert not view["hs_lookup"] and not view["submit_blocker"]
    config = get_settings()
    monkeypatch.setattr(config, "DHL_DPS_D_ENABLED", False)
    saved = post(client, "save", read(client), form=view["form"])
    assert saved["submit_blocker"] and saved["status"] == "draft"
    post(client, "submit", saved, 409)
    monkeypatch.setattr(config, "DHL_DPS_D_ENABLED", True)
    monkeypatch.setattr(config, "DHL_DPS_C_ENABLED", False)
    enabled = read(client)
    assert not enabled["submit_blocker"]
    enabled["form"]["extra"]["contrNo"] = ""
    post(client, "submit", enabled, 422)
    with sessions() as db:
        db.get(Invoice, 10).express_channel = "DHL普货"
        db.commit()
    mismatch = read(client)
    assert mismatch["kind"] == "D" and mismatch["blocking_reason"]
    post(client, "submit", mismatch, 409)


def test_config_off_stale_invoice_billing_and_environment(shipping, monkeypatch):
    client, sessions, *_ = shipping
    view = prepare(shipping, monkeypatch)
    settings = get_settings()
    monkeypatch.setattr(settings, "DHL_DPS_9610_ENABLED", False)
    post(client, "submit", view, 409)
    saved = post(client, "save", read(client))
    assert saved["submit_blocker"] and saved["status"] == "draft"
    post(client, "submit", saved, 409)
    monkeypatch.setattr(settings, "DHL_DPS_9610_ENABLED", True)
    monkeypatch.setattr(settings, "SHIPPING_DHL_9610_ACCOUNT", "000000005")
    assert "月结账号" in read(client)["submit_blocker"]
    monkeypatch.setattr(settings, "SHIPPING_SANDBOX", True)
    assert read(client) is None
    post(client, "save", saved, 404)
    monkeypatch.setattr(settings, "SHIPPING_SANDBOX", False)
    with sessions() as db:
        db.get(Invoice, 10).express_channel = "DHL普货"
        db.commit()
    assert read(client)["blocking_reason"]
    post(client, "save", read(client), 409)


def test_multiple_shipments_validation_and_permissions(shipping, monkeypatch):
    client, sessions, *_ = shipping
    view = prepare(shipping, monkeypatch)
    post(client, "submit", view, 422, form={**view["form"], "weight_kg": "0.01"})
    post(client, "submit", view, 422, form={**view["form"], "extra": {"account": "not-allowed"}})
    post(client, "save", view, 422, account="not-allowed")
    saved = post(client, "save", view)
    new = issue(client, draft(client))
    assert read(client)["shipment_id"] == new["id"]
    assert read(client, saved["shipment_id"])["status"] == "draft"
    post(client, "save", saved, 409, shipment_id=new["id"])
    with sessions() as db:
        actor = db.get(ArkUser, 7)
        actor.roles = [ArkRole(name="declare", label="Declare", permissions=[
            ArkPermission(code=k, module=k.split(":")[0], action="write", label=k)
            for k in declarations.PERMISSIONS])]
        db.commit()
    assert client.get("/10").status_code == 403
    assert read(client)["status"] == "new"
    with sessions() as db:
        db.get(Invoice, 10).sales_user_id = db.get(Invoice, 10).created_by = 9
        db.commit()
    assert client.get(URL).status_code == 404
    post(client, "save", saved, 404)
    with sessions() as db:
        db.get(ArkUser, 7).roles[0].permissions = []
        db.commit()
    assert client.get(URL).status_code == 403
    post(client, "save", saved, 403)


def test_fedex_timeout_auto_receipt_and_read_only_refresh(shipping, monkeypatch):
    client, sessions, *_ = shipping
    view = prepare(shipping, monkeypatch, "FEDEX普货")
    calls = []

    def submit(payload, settings):
        calls.append("submit")
        raise TimeoutError("invisible")

    def query(payload, settings):
        during = read(client)
        assert during["querying"] and not during["can_refresh"]
        post(client, "refresh", during, 409)
        calls.append("query")
        return Result("pending", "暂未收到回执") if len(calls) == 2 else Result("completed", "已放行", "REL")

    monkeypatch.setattr(fedex_declaration, "submit", submit)
    monkeypatch.setattr(fedex_declaration, "query", query)
    monkeypatch.setattr(declaration_poll, "SessionLocal", sessions)
    view["form"]["items"][0]["unit_price"] = "6.00"
    post(client, "submit", view, 422)
    assert not calls
    view["form"]["items"][0]["unit_price"] = "5.00"
    uncertain = post(client, "submit", view)
    assert uncertain["status"] == "uncertain" and uncertain["can_refresh"] and "invisible" not in str(uncertain)
    post(client, "submit", uncertain, 409)
    waiting = post(client, "refresh", uncertain)
    assert waiting["status"] == "uncertain" and not waiting["can_record"]
    with sessions() as db:
        db.get(Declaration, view["shipment_id"]).next_query_at = clock.beijing_now() - timedelta(seconds=10)
        db.commit()
    declaration_poll.poll_receipts()
    declaration_poll.poll_receipts()
    assert calls == ["submit", "query", "query"]
    final = read(client)
    assert final["status"] == "completed" and final["receipt"] == "REL"
    post(client, "refresh", final, 409)


def test_stuck_submit_beijing_midnight(shipping, monkeypatch):
    class Clock(datetime):
        instant = datetime(2026, 12, 15, 15, 59, 59, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz or timezone.utc)

    monkeypatch.setattr(clock, "datetime", Clock)
    client, sessions, *_ = shipping
    view = prepare(shipping, monkeypatch)
    saved = post(client, "save", view)
    assert saved["updated_at"] == "2026-12-15T23:59:59+08:00"
    Clock.instant += timedelta(seconds=1)
    updated = post(client, "save", saved)
    assert updated["events"][0]["created_at"] == "2026-12-16T00:00:00+08:00"
    with sessions() as db:
        db.get(Declaration, view["shipment_id"]).status = "submitting"
        db.commit()
    assert read(client)["status"] == "submitting"
    Clock.instant += timedelta(minutes=6)
    stale = read(client)
    assert stale["status"] == "uncertain" and stale["can_record"]
    post(client, "submit", stale, 409)


def test_schema_upgrade_downgrade(monkeypatch):
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("declaration_migration",
        Path(__file__).parents[1] / "alembic/versions/305_invoice_declarations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with create_engine("sqlite://").begin() as connection:
        monkeypatch.setattr(module, "op", Operations(MigrationContext.configure(connection)))
        module.upgrade()
        assert inspect(connection).get_table_names() == ["ark_invoice_declaration_events", "ark_invoice_declarations"]
        module.downgrade()
        assert inspect(connection).get_table_names() == []


def test_paypal_does_not_inherit_an_old_alibaba_number(shipping, monkeypatch):
    client, sessions, *_ = shipping
    view = prepare(shipping, monkeypatch)
    with sessions() as db:
        invoice = db.get(Invoice, 10)
        invoice.internal_payment_method = "PayPal"
        invoice.paypal_invoice_no = "PP-123"
        db.commit()
    post(client, "save", view, 409)
    latest = read(client)
    assert latest["form"]["order_no"] == "PP-123" and "PayPal" in latest["warning"]


def test_legacy_live_permissions_are_required_on_write(shipping, monkeypatch):
    from app.invoice import edit_authority
    from app.auth import service as auth_service
    client, sessions, *_ = shipping
    view = prepare(shipping, monkeypatch)
    draft_body = draft(client)
    monkeypatch.setattr(edit_authority, "prepare_local",
                        lambda db, iid, user, *codes: (db.get(Invoice, iid), user))
    monkeypatch.setattr(auth_service, "get_live_user_authorization",
                        lambda db, uid: (["sales"], ["invoice:write"]))
    post(client, "save", view, 403)
    assert client.post("/10", json=dict(draft_body, revision="a" * 64)).status_code == 403


def test_fedex_hs_is_scoped_to_editable_shipment(shipping, monkeypatch):
    client, sessions, *_ = shipping
    view = prepare(shipping, monkeypatch, "FEDEX普货")
    assert view["hs_lookup"]
    data = {"shipment_id": view["shipment_id"], "code": "6704200000"}
    url = URL + "/hs-code"
    result = client.post(url, json=data)
    assert result.status_code == 200 and "no-store" in result.headers["cache-control"]
    assert result.json()["data"]["items"][0]["unit1"] == "035"
    for invalid in (dict(name="发", code=""), dict(code="123"), dict(code=""), dict(codes=[data["code"]]),
                    dict(code="", codes=["6704"]), dict(code="", codes=[data["code"]] * 21)):
        assert client.post(url, json={**data, **invalid}).status_code == 422
    assert client.post(url, json=dict(data, shipment_id=999)).status_code == 404
    assert client.post(url, json=dict(data, code="", codes=[data["code"]])).json() == result.json()
    monkeypatch.setattr(get_settings(), "FEDEX_DECLARATION_ENABLED", False)
    assert not read(client)["hs_lookup"] and client.post(url, json=data).status_code == 409
    monkeypatch.setattr(get_settings(), "FEDEX_DECLARATION_ENABLED", True)
    with sessions() as db:
        db.get(ArkUser, 7).roles = []
        db.commit()
    assert client.post(url, json=data).status_code == 403


@pytest.mark.parametrize("channel", ["FEDEX9610", "DHL普货"])
def test_no_hs_on_other_channels(shipping, monkeypatch, channel):
    client = shipping[0]
    view = prepare(shipping, monkeypatch, channel)
    assert not view["hs_lookup"]
    assert client.post(URL + "/hs-code", json=dict(shipment_id=view["shipment_id"], name="假发")).status_code == 409


def test_hs_submission_checked_before_claim_and_rechecks_revision(shipping, monkeypatch):
    client, sessions, *_ = shipping
    view = post(client, "save", prepare(shipping, monkeypatch, "FEDEX普货"))
    rules = fedex_hs.lookup_many
    monkeypatch.setattr(fedex_declaration, "submit", lambda *_: pytest.fail("must not dispatch"))
    line = view["form"]["items"][0]
    for key, invalid in [("model", "0|2|"), ("qtyLegalFirst", "2")]:
        original = line["extra"][key]
        line["extra"][key] = invalid
        post(client, "submit", view, 422)
        line["extra"][key] = original
    monkeypatch.setattr(fedex_hs, "lookup_many", lambda *_: {line["hs_code"]: dict(
        hs_code=line["hs_code"], restricted=True)})
    post(client, "submit", view, 422)

    def unavailable(*args):
        raise fedex_hs.LookupFailure("hidden")

    monkeypatch.setattr(fedex_hs, "lookup_many", unavailable)
    post(client, "submit", view, 422)
    assert read(client)["revision"] == view["revision"]

    def changed(*args):
        with sessions() as db:
            db.get(Invoice, 10).status = "cancelled"
            db.commit()
        return rules(*args)

    monkeypatch.setattr(fedex_hs, "lookup_many", changed)
    post(client, "submit", view, 409)
    with sessions() as db:
        assert db.get(Declaration, view["shipment_id"]).status == "draft"
