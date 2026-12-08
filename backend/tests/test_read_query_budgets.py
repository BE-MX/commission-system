"""HTTP contracts and SQL budgets for reads that used to query each result row."""

from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.api.commission import router as commission_router
from app.auth.utils import create_access_token
from app.commission.query_service import batch_progress_by_id
from app.core.database import get_db
from app.domestic import constants as C, order_kind_service
from app.domestic.models import (
    DomesticItemProgress, DomesticItemUnit, DomesticOrder, DomesticOrderItem,
    DomesticProduct, DomesticReportLog, DomesticReportUnit, DomesticRouteRule,
    DomesticSkipLog, DomesticSkipUnit,
)
from app.domestic.router import router as domestic_router
from app.domestic.shipment_models import DomesticShipmentLine, DomesticShipmentUnit
from app.domestic_followup.models import (
    DomesticFollowup, DomesticFollowupAttachment, DomesticFollowupItem,
    DomesticFollowupRecording,
)
from app.domestic_followup.router import router as followup_router
from app.models.commission import (
    CommissionBatch, CommissionBatchConfirmation, CommissionBatchFeedback, CommissionDetail,
)
from app.production.models import Process, ProcessRoute, ProcessRouteStep
from app.system.models import SysDict
from tests.domestic_followup_helpers import make_customer, make_shipment, make_user


STAMP = datetime(2026, 8, 12, 9, 30)
FOLLOWUPS = "/api/domestic-followup/followups"
ORDERS = "/api/domestic/orders"
BATCHES = "/api/v1/commission/batch/list"
OPTIONS = "/api/domestic/options"
SNAPSHOTS = Path(__file__).with_name("fixtures") / "read_query_budgets.json"


def seed_followups(db, owner, other):
    for index in range(22):
        author = make_user(db, f"跟进员工{index}")
        customer = make_customer(db, owner if index % 2 == 0 else other, f"门店{index}")
        followup = DomesticFollowup(
            customer_id=customer.id, author_user_id=author.id, status="confirmed",
            followup_date=STAMP.date(), created_at=STAMP, request_id=f"followup-{index}",
            summary=f"已确认跟进{index}", state_changes=["客户有反馈"],
        )
        db.add(followup)
        db.flush()
        if index % 2 == 0:
            for kind, seq, status in [("issue", 1, "open"), ("content", 2, None),
                                      ("content", 1, None), ("issue", 2, "withdrawn")]:
                db.add(DomesticFollowupItem(
                    followup_id=followup.id, customer_id=customer.id, kind=kind, seq=seq,
                    status=status, text=f"{kind}-{seq}", created_at=STAMP,
                ))
            for seq, archived_at in [(2, None), (1, None), (3, STAMP)]:
                db.add(DomesticFollowupAttachment(
                    followup_id=followup.id, uploader_user_id=author.id, seq=seq,
                    file_path=f"fixture/{index}-{seq}.png", file_name=f"截图{seq}.png",
                    ocr_status="done", ocr_text=f"截图{seq}文字", archived_at=archived_at,
                ))
                db.add(DomesticFollowupRecording(
                    followup_id=followup.id, uploader_user_id=author.id, seq=seq,
                    file_key=f"fixture/{index}-{seq}.wav", file_name=f"录音{seq}.wav",
                    sha256=f"{index:02}{seq:02}".ljust(64, "0"), archived_at=archived_at,
                    created_at=STAMP, asr_status="done" if seq == 1 else "queued",
                ))
    db.add(DomesticFollowup(
        author_user_id=owner.id, status="draft", followup_date=STAMP.date(),
        request_id="followup-draft", created_at=STAMP,
    ))


def seed_options(db, processes):
    routes = {}
    for kind, category in [("business", "special"), ("business", "normal"), ("production", None)]:
        for product in C.PRODUCT_TYPES:
            route = ProcessRoute(name=order_kind_service.route_name(kind, category, product),
                                 status=0 if (kind, product) == ("production", "piece") else 1)
            db.add(route)
            db.flush()
            routes[kind, category, product] = route
            if (category, product) != ("normal", "piece"):
                db.add_all(ProcessRouteStep(route_id=route.id, process_id=process.id, step_order=seq)
                           for seq, process in enumerate(processes, 1))
    craft = C.ATTR_DICTS["cap"]["craft"]
    for dict_type in (C.ORDER_TYPE_DICT, C.ORDER_CHANNEL_DICT, C.CUSTOMER_SOURCE_DICT, craft, f"{craft}_special"):
        db.add_all(SysDict(type=dict_type, code=code, label=f"显示{code}", sort=sort, is_active=active)
                   for code, sort, active in [("B", 10, True), ("A", 0, True), ("C", 10, True), ("D", 0, False)])
    return routes["business", "normal", "cap"], routes["business", "special", "cap"]


def seed_order(db, owner):
    processes = [Process(name="判定", show_in_domestic_track=False), Process(name="完成")]
    db.add_all(processes)
    db.flush()
    normal, special = seed_options(db, processes)
    db.add(DomesticRouteRule(
        route_id=normal.id, process_id=processes[0].id, rule_type="decision",
        config_json={"options": [{"code": "a", "label": "直接通过"}]},
    ))
    customer = make_customer(db, owner, "订单门店")
    product = DomesticProduct(attrs_key="fixture-cap", name="测试头套", product_type="cap", craft="A", length="15厘米")
    db.add(product)
    db.flush()
    order = DomesticOrder(
        domestic_no="DO-FIXTURE", order_no="客户单号01", customer_id=customer.id, order_date=STAMP.date(),
        created_by=owner.id, created_at=STAMP, order_type="A", order_channel="B", next_line_no=8,
    )
    db.add(order)
    db.flush()
    shipment = make_shipment(db, customer, owner, STAMP)
    shipment_line_id = db.scalar(select(DomesticShipmentLine.id).filter_by(shipment_id=shipment.id))
    for index, status in enumerate([0, 0, 0, 0, C.ITEM_SHIPPED, C.ITEM_TERMINATED, 0], 1):
        route = None if index == 7 else (normal if index % 2 else special)
        item = DomesticOrderItem(
            order_id=order.id, product_id=product.id, product_name=product.name,
            attrs_snapshot={"product_type": "cap", "craft": "A", "length": "15厘米"},
            line_no=index, route_id=route.id if route else None,
            order_qty=3, unit_price=45, original_price=50, discount_amount=5,
            base_price_version_snapshot=2, pricing_version="v1", pricing_rule="manual_override",
            status=status, remark=f"明细{index}",
        )
        db.add(item)
        db.flush()
        if route is None:
            continue
        units = [DomesticItemUnit(item_id=item.id, unit_no=seq, status=active)
                 for seq, active in [(1, 1), (3, 1), (5, 1), (6, 2)]]
        db.add_all(units)
        db.flush()
        for seq, process in enumerate(processes, 1):
            progress = DomesticItemProgress(item_id=item.id, route_id=route.id, process_id=process.id, step_order=seq)
            db.add(progress)
            db.flush()
            for name, revoked, unit in [("旧报工人", 0, units[0]), ("新报工人", 0, units[1]), ("已撤销", 1, units[2])]:
                log = DomesticReportLog(
                    item_id=item.id, progress_id=progress.id, process_id=process.id, step_order=seq,
                    report_qty=1, reported_by_user_id=owner.id, reported_by_name=name, reported_at=STAMP, revoked=revoked,
                )
                db.add(log)
                db.flush()
                db.add(DomesticReportUnit(log_id=log.id, unit_id=unit.id, progress_id=progress.id, completed_at=STAMP))
            skip = DomesticSkipLog(item_id=item.id, progress_id=progress.id, skip_qty=1,
                                   source="manual", created_by_user_id=owner.id)
            db.add(skip)
            db.flush()
            db.add(DomesticSkipUnit(skip_log_id=skip.id, unit_id=units[2].id, progress_id=progress.id))
        if index == 1:
            db.add(DomesticShipmentUnit(line_id=shipment_line_id, unit_id=units[0].id))
    return order.id


def seed_batches(db):
    for index in range(6):
        batch = CommissionBatch(batch_name=f"批次{index}", status="confirming" if index < 5 else "voided",
                                period_start=STAMP.date(), period_end=STAMP.date(), created_at=STAMP)
        db.add(batch)
        db.flush()
        for user, supervisor, second, status in [("只作废", None, None, "voided"),
                                                  ("销售", "主管", "销售", "pending")][:1 if index == 0 else 2]:
            db.add(CommissionDetail(batch_id=batch.id, payment_id="P1", order_id="D1", customer_id="C1",
                                     payment_amount=100, salesperson_id=user, supervisor_id=supervisor,
                                     second_supervisor_id=second, salesperson_rate=0.02,
                                     salesperson_commission=2, status=status))
        db.add(CommissionBatchConfirmation(batch_id=batch.id, ark_user_id="1", confirmation_text="合计",
                                           business_user_ids=["", "无关", " 销售 , 销售 ", "销售,主管"][index % 4]))
        db.add(CommissionBatchConfirmation(batch_id=batch.id, ark_user_id="2", confirmation_text="合计",
                                           business_user_ids="主管", status="revoked"))
        db.add_all(CommissionBatchFeedback(batch_id=batch.id, ark_user_id="1", content="测试反馈")
                   for _ in range(index % 3))


@pytest.fixture
def measured_api(db, engine):
    owner = make_user(db, "订单员工")
    other = make_user(db, "其他员工")
    user_ids = {"admin": owner.id, "owner": owner.id, "outsider": other.id, "ungranted": other.id}
    seed_followups(db, owner, other)
    order_id = seed_order(db, owner)
    seed_batches(db)
    db.commit()

    app = FastAPI()
    app.include_router(followup_router, prefix="/api/domestic-followup")
    app.include_router(domestic_router, prefix="/api/domestic")
    app.include_router(commission_router, prefix="/api/v1/commission")

    def isolated_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = isolated_db

    def measure(path, role="admin", params=None):
        token = create_access_token({
            "sub": str(user_ids[role]), "roles": ["super_admin"] if role == "admin" else [],
            "permissions": [] if role == "ungranted" else ["domestic_followup:read", "domestic:read", "commission:read"],
        })
        statements = []

        def count(_conn, _cursor, statement, _params, _context, _many):
            statements.append(statement.split(maxsplit=1)[0])

        event.listen(engine, "before_cursor_execute", count)
        try:
            response = client.get(path, params=params, headers={"Authorization": f"Bearer {token}"})
        finally:
            event.remove(engine, "before_cursor_execute", count)
        return response, statements

    with TestClient(app) as client:
        yield measure, order_id


def workbook_parts(content):
    """Compare every workbook part, excluding the generated document timestamps."""
    with ZipFile(BytesIO(content)) as workbook:
        parts = {name: workbook.read(name) for name in workbook.namelist()}
    root = ElementTree.fromstring(parts["docProps/core.xml"])
    for field in ("created", "modified"):
        root.find(f"{{http://purl.org/dc/terms/}}{field}").text = "fixed"
    parts["docProps/core.xml"] = ElementTree.tostring(root)
    hashes = {}
    for name, part in parts.items():
        if name.endswith((".xml", ".rels")):
            # openpyxl can use either lxml or the standard library XML writer.
            part = ElementTree.canonicalize(part, rewrite_prefixes=True).encode("utf-8")
        hashes[name] = sha256(part).hexdigest()
    return hashes


@pytest.mark.parametrize("case, path, role, params, limit", [
    ("followups", FOLLOWUPS, "admin", None, 7),
    ("followups_scoped", FOLLOWUPS, "owner", {"page": 2, "page_size": 5, "keyword": "content"}, 7),
    ("followups_empty_page", FOLLOWUPS, "owner", {"page": 4, "page_size": 5}, 2),
    ("order_detail", ORDERS + "/{order_id}", "owner", None, 17),
    ("order_export", ORDERS + "/{order_id}/export", "owner", None, 17),
    ("order_outsider", ORDERS + "/{order_id}", "outsider", None, 1),
    ("export_outsider", ORDERS + "/{order_id}/export", "outsider", None, 1),
    ("commission_batches", BATCHES, "owner", {"page_size": 5}, 5),
    ("commission_derived_sort", BATCHES, "owner", {"status": "confirming", "sort_field": "confirmed_count",
                                                   "sort_order": "desc", "page_size": 2, "page": 2}, 5),
    ("commission_empty_page", BATCHES, "owner", {"page_size": 5, "page": 3}, 2),
    ("commission_forbidden", BATCHES, "ungranted", None, 0),
    ("order_options", OPTIONS, "owner", None, 2),
    ("options_forbidden", OPTIONS, "ungranted", None, 0),
])
def test_http_contract_and_query_budget(measured_api, case, path, role, params, limit):
    measure, order_id = measured_api
    response, statements = measure(path.format(order_id=order_id), role, params)
    observed = {"status": response.status_code, "content_type": response.headers["content-type"]}
    if case == "order_export":
        observed["content_disposition"] = response.headers["content-disposition"]
        observed["workbook_parts"] = workbook_parts(response.content)
    else:
        observed["json"] = response.json()
    baseline = json.loads(SNAPSHOTS.read_text(encoding="utf-8"))[case]
    assert observed == baseline["response"]
    print(f"{case}: {baseline['queries']} -> {len(statements)} SQL (limit {limit})")
    assert len(statements) <= limit
    assert all(statement == "SELECT" for statement in statements)


def test_commission_progress_chunks_unique_batches_and_detail_roles(db, engine):
    seed_batches(db)
    db.add_all(CommissionDetail(batch_id=2, payment_id=f"R{index}", order_id="D1", customer_id="C1",
                                payment_amount=100, salesperson_id=user, salesperson_rate=0.02,
                                salesperson_commission=2, status="pending")
               for index, user in enumerate(("user", "user", "USER")))
    db.add(CommissionBatchConfirmation(batch_id=2, ark_user_id="3", confirmation_text="合计",
                                       business_user_ids="user,USER"))
    db.flush()

    unique_batch_ids = [3, *range(1000, 1499), 2]
    statements = []

    def record(_conn, _cursor, statement, parameters, _context, _many):
        statements.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", record)
    try:
        progress = batch_progress_by_id(db, [*unique_batch_ids, 3, 2])
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert len(statements) == 6
    first_chunk, second_chunk = tuple(unique_batch_ids[:-1]), (unique_batch_ids[-1],)
    assert [tuple(value for value in params if isinstance(value, int)) for _, params in statements] == (
        [first_chunk] * 3 + [second_chunk] * 3
    )
    assert list(progress) == unique_batch_ids
    assert (progress[3].expected_confirm_count, progress[3].confirmed_count, progress[3].feedback_count) == (2, 1, 2)
    assert progress[2].model_dump() == {
        "expected_confirm_count": 4, "confirmed_count": 2, "pending_confirm_count": 2,
        "feedback_count": 1, "confirmation_status": "partial_confirmed",
    }
    detail_sql, params = next((sql, params) for sql, params in statements
                              if "FROM commission_detail" in sql and 2 in params)
    detail_rows = db.connection().exec_driver_sql(detail_sql, params).all()
    assert sorted(row[1] for row in detail_rows) == ["USER", "user", "销售"]
