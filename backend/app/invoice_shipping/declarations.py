"""One declaration per issued waybill. Claim the exact reviewed version before dispatch."""
from datetime import timedelta
from decimal import Decimal
import hashlib
import logging

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.time import beijing_now, to_beijing_time
from app.finance.models import Currency
from app.invoice.linked_sync_service import edit_version
from app.invoice_shipping import declaration_form as forms, fedex_hs, service
from app.invoice_shipping.declaration_types import Result
from app.invoice_shipping.models import Declaration, DeclarationEvent, Shipment

logger = logging.getLogger(__name__)
PERMISSIONS = ("invoice:write", "invoice_declaration:write")
EDITABLE = {"new", "draft", "rejected"}
WAITING = {"pending", "uncertain"}
TIMEOUT = timedelta(minutes=5)


def _status(row):
    if not row:
        return "new"
    if row.status == "submitting" and row.updated_at <= beijing_now() - TIMEOUT:
        return "uncertain"
    return row.status


def _blocker(invoice, shipment):
    if invoice.status in {"deleted", "cancelled", "cancel_pending"} or invoice.commerce_status in {"cancelled", "closed"}:
        return "订单已关闭或正在取消，不能操作申报单。"
    if invoice.linked_sync_id:
        return "订单同步中，请稍后再试。"
    channel = forms.channel_for(shipment)
    if not channel or not channel.startswith(shipment.carrier):
        return "历史运单缺少制单渠道，无法安全匹配申报类型，请联系管理员核对。"
    if channel != forms.invoice_channel(invoice) or invoice.currency != shipment.request_data["currency"]:
        return "订单渠道或币种与制单记录不一致，请先核对运单。"
    return ""


def _view(invoice, shipment, row, settings):
    kind, adapter = forms.route(shipment)
    fields = adapter.fields(kind) if adapter else []
    if shipment.carrier == "FEDEX" and shipment.request_data["recipient"]["country"] == "US":
        for field in fields:
            if field["key"] == "htsCode":
                field["required"] = True
    status = _status(row)
    channel = forms.channel_for(shipment)
    blocker = _blocker(invoice, shipment)
    activation = forms.configured(shipment, settings)
    queryable = adapter and adapter.can_query(kind)
    querying = bool(row and row.query_until and row.query_until > beijing_now())
    version = edit_version(invoice)
    identity = (invoice.id, version, invoice.status, invoice.commerce_status, shipment.id, shipment.sandbox,
                shipment.tracking_no, channel, row.version if row else 0, status, blocker, activation)
    revision = hashlib.sha256(repr(identity).encode()).hexdigest()
    warnings = []
    if version != shipment.source_version:
        warnings.append("制单后订单有变更，请核对运单和申报商品。")
    if kind == "9610" and invoice.internal_payment_method == "PayPal" and status in EDITABLE:
        warnings.append("请核实 PayPal 账单号是否适合作为本次申报的平台订单号，并核对电商平台资料。")
    message = row.message if row else ""
    if row and row.status != status:
        message = "未收到提交结果，请先核对回执，勿重复申报。"
    if status in WAITING and queryable and activation:
        message += " " + activation
    return {
        "shipment_id": shipment.id, "tracking_no": shipment.tracking_no, "channel": channel,
        "carrier": shipment.carrier, "kind": kind, "manual": not adapter, "status": status,
        "account_label": shipment.request_data.get("dhl_account_label", ""),
        "revision": revision, "form": row.form_data if row else forms.default_form(invoice, shipment, fields),
        "issues": (row.carrier_context or {}).get("issues", []) if status == "draft" else [],
        "fields": fields, "blocking_reason": blocker, "submit_blocker": activation,
        "warning": " ".join(warnings),
        "querying": querying,
        "hs_lookup": (channel == "FEDEX普货" and status in EDITABLE and not blocker and not activation),
        "can_refresh": bool(status in WAITING and queryable and not activation and not querying),
        "can_record": bool(not blocker and ((not adapter and status in EDITABLE)
                           or (status in WAITING and not queryable))),
        "message": message, "receipt": row.receipt if row else "",
        "updated_at": to_beijing_time(row.updated_at) if row else None,
    }


def detail(db, invoice_id, claims, shipment_id=None):
    invoice, _ = service._authorize(db, invoice_id, claims, permissions=PERMISSIONS)
    settings = get_settings()
    rows = service._history(db, invoice, settings.SHIPPING_SANDBOX)
    issued = [s for s in rows if s.status == "created" and s.tracking_no]
    shipment = next((s for s in issued if shipment_id is None or s.id == shipment_id), None)
    if shipment_id is not None and not shipment:
        raise HTTPException(404, "本订单没有该运单。")
    declarations = {r.shipment_id: r for r in db.scalars(select(Declaration).where(
        Declaration.shipment_id.in_([s.id for s in issued])))} if issued else {}
    selected = None
    if shipment:
        selected = _view(invoice, shipment, declarations.get(shipment.id), settings)
        events = db.execute(select(DeclarationEvent.status, DeclarationEvent.message, DeclarationEvent.created_at,
                                   DeclarationEvent.receipt).where(DeclarationEvent.shipment_id == shipment.id)
                            .order_by(DeclarationEvent.version.desc()))
        selected["events"] = [{"status": e.status, "message": e.message, "receipt": e.receipt,
                               "created_at": to_beijing_time(e.created_at)} for e in events]
    return {
        "invoice_no": invoice.invoice_no, "sandbox": settings.SHIPPING_SANDBOX, "selected": selected,
        "shipments": [{"id": s.id, "tracking_no": s.tracking_no, "carrier": s.carrier,
                       "channel": forms.channel_for(s), "status": _status(declarations.get(s.id))} for s in issued],
    }


def _payload(shipment, row, settings):
    return {
        "kind": forms.route(shipment)[0], "account": forms.account(shipment, settings)[0],
        "tracking_no": shipment.tracking_no, "reference": shipment.reference,
        "created_at": shipment.updated_at, "submitted_at": row.submitted_at, "shipment": shipment.request_data,
        "context": row.carrier_context, "receipt": row.receipt, "form": row.form_data,
    }


def _commit(db):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "申报记录已变化，请重新查询。") from None
    except Exception:
        db.rollback()
        raise


def _change(db, row, actor, status, message, receipt="", *, snapshot=False):
    row.status, row.message, row.receipt = status, message[:500], receipt[:160]
    row.version += 1
    row.updated_at = beijing_now()
    db.flush()
    db.add(DeclarationEvent(shipment_id=row.shipment_id, version=row.version, actor_id=actor,
                            status=status, message=row.message, receipt=row.receipt, created_at=row.updated_at,
                            snapshot=row.form_data if snapshot else None))


def _target(db, invoice_id, claims, request, settings, *, write=True, automatic=False):
    permissions = (*PERMISSIONS, "invoice_shipping:write") if automatic else PERMISSIONS
    invoice, actor = service._authorize(db, invoice_id, claims, write=write, permissions=permissions)
    stmt = select(Shipment).where(
        Shipment.id == request.shipment_id, Shipment.invoice_id == invoice_id, Shipment.status == "created",
        Shipment.sandbox == settings.SHIPPING_SANDBOX, Shipment.customer_id == invoice.customer_id,
    )
    shipment = db.scalar(stmt.with_for_update() if write else stmt)
    if not shipment or not shipment.tracking_no:
        raise HTTPException(404, "本订单没有该运单。")
    row = db.get(Declaration, shipment.id, with_for_update=write)
    view = _view(invoice, shipment, row, settings)
    if isinstance(request, forms.Target) and view["revision"] != request.revision:
        raise HTTPException(409, "订单或申报状态已变化，请重新核对，勿重复提交。")
    return invoice, actor, shipment, row, view


def _lookup_error():
    # This happens before reserving a submission, so the operator may keep editing the draft.
    return HTTPException(422, "FedEx 商品编码查询暂不可用，尚未提交申报。请保存草稿后重试。")


def hs_codes(db, invoice_id, claims, request):
    settings = get_settings()
    _, _, _, _, view = _target(db, invoice_id, claims, request, settings, write=False)
    if not view["hs_lookup"]:
        raise HTTPException(409, "当前运单不能查询 FedEx 商品编码。")
    if request.codes and (request.code or request.name):
        raise HTTPException(422, "批量查询只接受十位商品编码列表。")
    if not (request.code or request.name or request.codes) or (request.name and len(request.name) < 2):
        raise HTTPException(422, "请输入至少四位商品编码或两个字的商品名称。")
    db.rollback()
    try:
        if request.codes:
            items = list(fedex_hs.lookup_many(settings, request.codes).values())
        else:
            items = fedex_hs.lookup(settings, code=request.code, name=request.name)
    except fedex_hs.LookupFailure:
        raise _lookup_error() from None
    return {"items": items}


def _check_hs_before_submit(db, invoice_id, claims, request, settings, rules=None):
    # Validate against current carrier rules without holding the invoice or employee lock.
    # The write below reacquires live authority and compares the reviewed version again.
    _, _, shipment, _, view = _target(db, invoice_id, claims, request, settings, write=False)
    if not view["hs_lookup"]:
        db.rollback()
        return
    form = request.form.model_dump()
    forms.validate_form(form, shipment, view["fields"], submit=True)
    codes = list(dict.fromkeys(item["hs_code"] for item in form["items"]))
    if len(form["items"]) > 20 or any(len(code) != 10 for code in codes):
        raise HTTPException(422, "FedEx C 类限 20 行商品，请填写十位 HS 编码。")
    db.rollback()
    if rules is None:
        try:
            rules = fedex_hs.lookup_many(settings, codes)
        except fedex_hs.LookupFailure:
            raise _lookup_error() from None
    for number, item in enumerate(form["items"], 1):
        rule = rules.get(item["hs_code"])
        reason = fedex_hs.validate_line(item, rule) if rule else "未找到匹配的 FedEx 商品编码。"
        if reason:
            raise HTTPException(422, f"第 {number} 行商品，{reason}")


def other_waybill(db, shipment):
    return db.scalar(select(Shipment.id).where(
        Shipment.invoice_id == shipment.invoice_id, Shipment.sandbox == shipment.sandbox,
        Shipment.id != shipment.id, Shipment.status.in_(("created", "creating", "uncertain")),
    ).limit(1)) is not None


def act(db, invoice_id, claims, request, action, *, auto_issues=None, hs_rules=None):
    automatic = auto_issues is not None
    settings = get_settings()
    if action == "submit":
        _check_hs_before_submit(db, invoice_id, claims, request, settings, hs_rules)
    invoice, actor, shipment, row, view = _target(db, invoice_id, claims, request, settings, automatic=automatic)
    if automatic and row:
        raise HTTPException(409, "本票已有申报记录，请重新核对。")
    if automatic and action == "submit" and (auto_issues or other_waybill(db, shipment)
                                             or shipment.source_version != edit_version(invoice)):
        raise HTTPException(422, "请核对订单变更、其他运单及分票金额。")
    if action == "refresh":
        if not view["can_refresh"]:
            raise HTTPException(409, "当前申报单不可在线查询。")
        refresh(db, shipment, row, settings, actor)
        return detail(db, invoice_id, claims, request.shipment_id)
    if view["blocking_reason"]:
        raise HTTPException(409, view["blocking_reason"])
    if action == "manual":
        if not view["can_record"]:
            raise HTTPException(409, "当前申报单不可登记官网结果。")
        if request.outcome == "rejected" and not request.note:
            raise HTTPException(422, "请填写官网明确退回的原因。")
    elif view["status"] not in EDITABLE:
        raise HTTPException(409, "已发起申报，请先核对回执，勿重复提交。")
    if action == "submit" and view["submit_blocker"]:
        raise HTTPException(409, view["submit_blocker"])
    form = request.form.model_dump()
    forms.validate_form(form, shipment, view["fields"], submit=action == "submit", manual=action == "manual")
    if automatic and action == "submit" and view["kind"] == "C" and form["currency"] != "CNY":
        currency = db.get(Currency, form["currency"])
        total = sum(Decimal(item["unit_price"]) * item["quantity"] for item in form["items"])
        if not currency or not currency.active or currency.rate_to_cny <= 0 or total * currency.rate_to_cny >= 5000:
            raise HTTPException(422, "请人工核对外币货值折算结果是否符合 C 类申报限额。")
    if not row:
        row = Declaration(shipment_id=shipment.id, version=0, channel=view["channel"], carrier_context={}, receipt="")
        db.add(row)
    elif view["status"] in WAITING and form != row.form_data:
        raise HTTPException(409, "登记回执不能同时修改已提交的申报资料。")
    row.form_data = form
    if action == "save":
        row.carrier_context = {"issues": auto_issues} if auto_issues else {}
        _change(db, row, actor, "draft", "建单后已自动预填，请核对申报资料。" if automatic else "已保存申报草稿。")
        _commit(db)
    elif action == "manual":
        message = "已人工核对官网退回。" if request.outcome == "rejected" else "已人工核对并登记官网结果。"
        _change(db, row, actor, request.outcome, message + request.note, request.receipt, snapshot=True)
        _commit(db)
    else:
        adapter = forms.route(shipment)[1]
        if shipment.carrier == "FEDEX" and row.submitted_at and beijing_now() < row.submitted_at + timedelta(seconds=11):
            raise HTTPException(422, "FedEx 要求两次申报间隔超过 10 秒，请稍后再试。")
        row.carrier_context, row.receipt = {}, ""
        payload = {**_payload(shipment, row, settings), "invoice_no": invoice.invoice_no}
        reason = adapter.validate(payload, settings)
        if reason:
            raise HTTPException(422, reason)
        row.submitted_at = beijing_now()
        row.next_query_at = row.submitted_at + TIMEOUT if view["carrier"] == "FEDEX" else None
        message = "建单后自动提交，正在等待承运商响应。" if automatic else "已确认提交，正在等待承运商响应。"
        _change(db, row, actor, "submitting", message, snapshot=True)
        dispatch(db, row, adapter.submit, payload, settings, actor, query=False)
    return detail(db, invoice_id, claims, request.shipment_id)


def refresh(db, shipment, row, settings, actor=None):
    adapter = forms.route(shipment)[1]
    payload = _payload(shipment, row, settings)
    if row.query_until and row.query_until > beijing_now():
        raise HTTPException(409, "正在查询本票回执，请稍后查看。")
    row.query_until = row.next_query_at = beijing_now() + TIMEOUT
    row.version += 1
    dispatch(db, row, adapter.query, payload, settings, actor, query=True)


def dispatch(db, row, call, payload, settings, actor, *, query):
    shipment_id, version, previous = row.shipment_id, row.version, _status(row)
    _commit(db)  # Release employee, invoice and declaration locks before network I/O.
    try:
        result = call(payload, settings)
        if result.status not in WAITING | {"completed", "rejected"}:
            raise ValueError("Unsupported declaration response")
    except Exception as exc:
        logger.warning("Declaration response uncertain shipment=%s type=%s", shipment_id, type(exc).__name__)
        print(f"[declaration] uncertain shipment={shipment_id} type={type(exc).__name__}", flush=True)
        result = Result("uncertain", "未取得可靠回执，请按运单号核对，勿重复提交。")
    row = db.get(Declaration, shipment_id, with_for_update=True, populate_existing=True)
    if row.version != version:
        db.rollback()
        return
    status = result.status
    if query and previous == "uncertain" and status == "pending" and not result.receipt:
        status = "uncertain"
    row.query_until = None
    row.carrier_context = result.context or row.carrier_context
    row.next_query_at = (beijing_now() + timedelta(minutes=10)
                         if status in WAITING and (query or row.channel == 'FEDEX普货') else None)
    receipt = result.receipt or row.receipt
    if (row.status, row.message, row.receipt) != (status, result.message, receipt):
        _change(db, row, actor, status, result.message, receipt)
    _commit(db)
