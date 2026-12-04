import json
import re
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from app.ai.models import AiPreset, AiProvider
from app.ai.text_snapshot import prepare_text_chat
from app.client_desk.models import ClientDeskUnlinkedRun
from app.client_desk.unlinked import worker
from app.invoice.models import Invoice
from app.shipping_inspection.shipment_link_service import _cross_border_prefill
from app.shipping_inspection.waybill_scope_service import is_9610
from tests.test_client_desk_unlinked import _evidence, _thread, env  # noqa: F401


ROOT = Path(__file__).resolve().parents[3]


def test_step5_weekly_review_requests_json_with_low_reasoning(env, monkeypatch):
    # 2026-12-01: The production-only Step 5 patch was missing from the next main candidate.
    # The generic snapshot test never exercised the weekly job that requests the options.
    monkeypatch.setattr(worker, "prepare_text_chat", prepare_text_chat)
    sent = []

    def model_reply(_db, *, trusted_text_snapshot, **_kwargs):
        sent.append(trusted_text_snapshot.preset.parameters)
        return {"content": json.dumps({"overview_md": "One lead"}), "finish_reason": "stop"}

    monkeypatch.setattr(worker, "chat", model_reply)
    with env.factory() as db:
        for table in (AiProvider.__table__, AiPreset.__table__):
            table.create(db.get_bind())
        db.add(AiProvider(id=7, name="Synthetic Step 5", provider_type="direct", api_type="openai",
                          api_base="https://api.stepfun.com/v1", is_enabled=True))
        db.add(AiPreset(preset_name=env.cfg.CLIENT_DESK_UNLINKED_PRESET_NAME, provider_id=7,
                        model="step-5", parameters={"max_tokens": 10000}, is_enabled=True))
        thread = _thread(db)
        db.add(ClientDeskUnlinkedRun(
            thread_id=thread.id, user_id=1, biz_date=date(2026, 11, 20), trigger_type="daily",
            run_seq=0, status="succeeded", one_line_summary="Quote requested",
            source_dependencies=_evidence(),
        ))
        db.commit()

        review = worker.generate_weekly(db, 1, today=date(2026, 11, 25))

    assert sent == [{"max_tokens": worker.MAX_WEEKLY_OUTPUT_TOKENS,
                     "response_format": {"type": "json_object"}, "reasoning_effort": "low"}]
    assert review.status == "succeeded"
    assert review.overview_md == "One lead"


def test_outbound_workers_ignore_newer_non_order_sync_logs():
    # 2026-11-13: A manually deleted outbound could not be safely recreated.
    # Later successful follow-up logs must not replace the winning order push in either worker.
    files = {"okki_outbound_creator.mjs": 2, "okki_outbound_poller.js": 2}
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE ark_invoice_sync_logs (id INTEGER, invoice_id INTEGER, success INTEGER, action TEXT)")
        db.executemany("INSERT INTO ark_invoice_sync_logs VALUES (?, ?, ?, ?)", [
            (100, 4, 1, "create"), (101, 4, 1, "update"), (102, 4, 1, "outbound_followup"),
            (103, 4, 0, "update"), (104, 5, 1, "update"),
        ])
        for filename, expected_queries in files.items():
            source = (ROOT / "deploy" / filename).read_text(encoding="utf-8")
            queries = re.findall(
                r"SELECT MAX\((?:l\.)?id\)(?: AS id)? FROM ark_invoice_sync_logs(?: l)? WHERE "
                r"(?:[^()`\"\n]|\([^()\n]*\))+?(?=\) AS |['\"]\s*,)",
                source,
            )
            assert len(queries) == expected_queries, filename
            for query in queries:
                sql = query.replace("i.id", "?")
                assert db.execute(sql, (4,)).fetchone() == (101,), (filename, sql)


def test_waybill_uses_the_same_dhl_declaration_scope_for_prefill_and_single_order(db):
    # 2026-11-24: Other carriers paired with convenient shipping were shown a DHL-only reminder.
    orders = {
        channel: Invoice(invoice_no=f"INC-{index}", order_type="stock", customer_id="100", sales_user_id=5,
                         customer_name="Synthetic buyer", invoice_date=date(2026, 11, 24),
                         created_by=5, xiaoman_order_id=str(index), express_channel=channel,
                         internal_payment_method="样例信保便捷发货", alibaba_order_no=f"AL-{index}")
        for index, channel in enumerate(("DHL9610", "FEDEX9610", "其他快递", None), start=1)
    }
    db.add_all(orders.values())
    db.flush()
    result = _cross_border_prefill(db, SimpleNamespace(), [row.xiaoman_order_id for row in orders.values()])

    expected_ids = {orders["DHL9610"].id, orders[None].id}
    assert result["is_9610"] is True
    assert {row["invoice_id"] for row in result["invoices"]} == expected_ids
    assert {row.id for row in orders.values() if is_9610(row)} == expected_ids
    other = _cross_border_prefill(db, SimpleNamespace(), [orders["其他快递"].xiaoman_order_id])
    assert other == {"is_9610": False, "invoices": []}
