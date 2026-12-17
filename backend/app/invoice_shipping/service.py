"""Invoice shipping: confirm a single attempt, release locks, then call the carrier."""
from datetime import date
import hashlib
import io
import logging
from uuid import uuid4

from fastapi import HTTPException
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.auth.models import ArkUser
from app.core.config import get_settings
from app.core.time import beijing_now
from app.invoice import edit_authority, read_authority, service as invoices
from app.invoice.linked_sync_service import edit_version
from app.invoice.models import Invoice
from app.invoice_shipping import carriers, declaration_defaults, declaration_form, dhl_billing, history, print_queue
from app.invoice_shipping.declaration_form import invoice_channel
from app.invoice_shipping.declaration_types import fedex_fingerprint
from app.invoice_shipping.draft import SERVICES, build_draft, carrier_for
from app.invoice_shipping.models import PrintJob, Shipment
from app.invoice_shipping.printer import PrintError, render_preview
from app.invoice_shipping.schemas import ShipmentRequest
from app.services.short_link import generate_short_code
from app.tracking.models import ShipmentTracking, Waybill

logger = logging.getLogger(__name__)
PERMISSIONS = ("invoice:write", "invoice_shipping:write")


def _authorize(db, invoice_id, claims, *, write=False, permissions=PERMISSIONS):
    invoice, user = _authorized_user(db, invoice_id, claims, write=write, permissions=permissions)
    return invoice, int(user["id"])


def _authorized_user(db, invoice_id, claims, *, write=False, permissions=PERMISSIONS):
    if write:
        try:
            invoice, user = edit_authority.prepare_local(db, invoice_id, claims, *permissions)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        if user is claims:
            # On installations without the portal authority table, refresh the JWT scope too.
            from app.auth.service import get_live_user_authorization
            roles, live_permissions = get_live_user_authorization(db, int(claims["sub"]))
            user = {**claims, "roles": roles, "permissions": live_permissions, "id": int(claims["sub"])}
    else:
        user = read_authority.current_user(db, claims, *permissions)
        invoice = invoices.get_invoice(db, invoice_id)
    if "super_admin" not in user["roles"]:
        if not user["roles"] or not set(permissions).issubset(user["permissions"]):
            raise HTTPException(403, "当前账号无权操作该订单单据")
        viewer = None if "invoice:read_all" in user["permissions"] else int(user["id"])
        # The employee write principal uses id. Native customer scope expects the same live actor in sub.
        principal = {**user, "sub": str(user["id"])}
        visible = invoices._visible_invoice_query(db, viewer_user_id=viewer, user=principal)
        if not visible.filter(Invoice.id == invoice_id).with_entities(Invoice.id).first():
            raise HTTPException(404, "订单不存在或不在可操作范围")
    if invoice is None:
        raise HTTPException(404, "订单不存在")
    return invoice, user


def _auto_allowed(invoice, user):
    return ("super_admin" in user["roles"] or "invoice_declaration:write" in user["permissions"]) and (
        declaration_form.route_for(invoice_channel(invoice))[1] is not None
    )


def _blocker(invoice, carrier, settings, billing):
    if not carrier:
        return "请先在订单中选择 FedEx 或 DHL 渠道。"
    if invoice.status in {"cancelled", "cancel_pending"} or invoice.commerce_status in {"cancelled", "closed"}:
        return "订单正在取消、已取消或已关闭，不能新建物流单。"
    if invoice.status == "draft" and not invoice.xiaoman_order_id and invoice.commerce_status != "confirmed":
        return "请先完成订单发票，再创建物流单。"
    if invoice.linked_sync_id:
        return "订单正在同步，请稍后再建单。"
    if billing and billing.blocker:
        return billing.blocker
    try:
        carriers.ensure_configured(carrier, settings)
    except carriers.CarrierRejected as exc:
        return str(exc)
    return ""


def _revision(invoice, settings, latest, billing):
    # Separate the test and production confirmations, including the very first shipment.
    raw = (invoice.id, edit_version(invoice), invoice.status, invoice.commerce_status,
           invoice.commerce_version, settings.SHIPPING_SANDBOX, latest.id if latest else 0, latest.status if latest else "")
    if billing:
        raw += (billing.channel, billing.fingerprint(settings.JWT_SECRET_KEY), billing.blocker)
    elif carrier_for(invoice) == "FEDEX":
        raw += (fedex_fingerprint(settings),)
    raw += (settings.SHIPPING_DECLARATION_PROFILES, declaration_form.activation(invoice_channel(invoice), settings))
    return hashlib.sha256(repr(raw).encode()).hexdigest()


def _history(db, invoice, sandbox, *, lock=False):
    rows = history.shipments(db, invoice.id, sandbox, lock=lock)
    if any(row.customer_id != invoice.customer_id for row in rows):
        raise HTTPException(409, "该订单的客户已变更，请先联系管理员核对历史运单。")
    return rows


def detail(db, invoice_id, claims):
    invoice, user = _authorized_user(db, invoice_id, claims)
    settings = get_settings()
    carrier = carrier_for(invoice)
    auto = _auto_allowed(invoice, user)
    hint = ""
    if auto:
        blocker = declaration_form.activation(invoice_channel(invoice), settings)
        hint = ("建单后自动预填申报草稿。" + blocker if blocker else
                "建单后将自动填写申报单，校验通过后自动提交申报，缺少资料时会提示补充。")
    billing = dhl_billing.resolve(invoice.express_channel, settings) if carrier == "DHL" else None
    rows = _history(db, invoice, settings.SHIPPING_SANDBOX)
    jobs = history.last_jobs(db, [r.id for r in rows])
    entries = [history.describe(row, jobs.get(row.id)) for row in rows]
    target = print_queue.destination(db, carrier) if carrier and not settings.SHIPPING_SANDBOX else None
    pending = [item for item in entries if item["print_status"] == "pending"]
    codes = {item["print_channel"] for item in pending}
    if target:
        codes.add(target)
    printers = print_queue.printers(db, codes)
    for item in pending:
        item["printer"] = printers.get(item["print_channel"], "")
    latest = rows[0] if rows else None
    draft = build_draft(db, invoice, carrier, settings)
    if latest and latest.status == "failed" and latest.source_version == edit_version(invoice):
        draft = {k: latest.request_data[k] for k in draft if k in latest.request_data}
    return {
        "auto_declare": auto, "auto_declare_hint": hint, "auto_declaration": None,
        "carrier": carrier or "", "invoice_no": invoice.invoice_no, "source_address": invoice.delivery_address or "",
        "revision": _revision(invoice, settings, latest, billing),
        "dhl_account_label": billing.label if billing else "",
        "draft": draft, "sandbox": settings.SHIPPING_SANDBOX,
        "printer": printers.get(target, ""),
        "blocking_reason": _blocker(invoice, carrier, settings, billing),
        "shipment": entries[0] if entries else None, "shipments": entries,
    }


def _reserve(db, invoice_id, claims, request: ShipmentRequest, settings):
    invoice, user = _authorized_user(db, invoice_id, claims, write=True)
    actor = int(user["id"])
    if request.auto_declare and not _auto_allowed(invoice, user):
        raise HTTPException(403, "当前账号或渠道不支持自动申报，请刷新后核对。")
    carrier = carrier_for(invoice)
    billing = dhl_billing.resolve(invoice.express_channel, settings) if carrier == "DHL" else None
    reason = _blocker(invoice, carrier, settings, billing)
    if reason:
        raise HTTPException(409, reason)
    rows = _history(db, invoice, settings.SHIPPING_SANDBOX, lock=True)
    last = rows[0] if rows else None
    if (request.previous_id != (last.id if last else None)
            or request.revision != _revision(invoice, settings, last, billing)
            or (last and last.status in ("creating", "uncertain"))):
        raise HTTPException(409, "订单、建单记录或月结账号已变化，请刷新核对，勿重复建单。")
    if request.service not in SERVICES[carrier] or request.currency != invoice.currency:
        raise HTTPException(422, "运输服务或币种与当前订单不一致。")
    now = beijing_now()
    reference = f"ARK-{invoice_id}-{uuid4().hex[:10]}"
    payload = request.model_dump(mode="json", exclude={"previous_id", "revision", "auto_declare"})
    # Match only the final confirmed recipient, shipper and goods, never an earlier editable draft.
    if request.auto_declare:
        declaration_defaults.prefill_hs(invoice, payload, settings)
    payload["reference"] = reference
    payload["express_channel"] = invoice_channel(invoice)
    if billing:
        payload.update(dhl_channel=billing.channel, dhl_account_label=billing.label,
                       dhl_account_fingerprint=billing.fingerprint(settings.JWT_SECRET_KEY))
    else:
        payload["fedex_account_fingerprint"] = fedex_fingerprint(settings)
    row = Shipment(invoice_id=invoice_id, customer_id=invoice.customer_id, carrier=carrier, sandbox=settings.SHIPPING_SANDBOX,
                   previous_id=request.previous_id or 0, status="creating", reference=reference,
                   source_version=edit_version(invoice), request_data=payload, created_by=actor,
                   created_at=now, updated_at=now)
    db.add(row)
    try:
        db.flush()
        row_id = row.id
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "已有建单请求，请刷新查看最新运单。") from None
    except Exception:
        db.rollback()
        raise
    # Keep the full number out of stored snapshots, including failed attempts.
    if billing:
        payload = {**payload, "dhl_account": billing.number}
    return row_id, carrier, payload


def _track(db, row):
    payload = row.request_data
    recipient = payload["recipient"]
    actor = db.get(ArkUser, row.created_by)
    inv = db.get(Invoice, row.invoice_id)
    if inv is None or inv.customer_id != row.customer_id:
        raise ValueError("订单客户已变更，请核对运单")
    owner = db.get(ArkUser, inv.sales_user_id) if inv.sales_user_id else None
    owner = owner or actor
    ding_id = owner.dingtalk_id or ""
    if len(ding_id) > 64:
        ding_id = ""
    carrier_name = "FedEx" if row.carrier == "FEDEX" else "DHL"
    db.add(Waybill(waybill_no=row.tracking_no, carrier=carrier_name, recipient_name=recipient["name"],
                   recipient_country=recipient["country"], ship_date=date.fromisoformat(payload["ship_date"]),
                   entry_source="invoice", created_by=actor.username[:50]))
    db.add(ShipmentTracking(
        waybill_no=row.tracking_no, carrier=row.carrier, carrier_name=carrier_name,
        receiver_name=recipient["name"], receiver_country=recipient["country"], receiver_city=recipient["city"],
        receiver_company=recipient["company"], sender_name=payload["shipper"]["name"],
        sender_company=payload["shipper"]["company"], short_code=generate_short_code(db),
        dingtalk_user_id=ding_id, dingtalk_user_name=owner.username,
        is_active=True,
    ))


def create(db, invoice_id, claims, request):
    settings = get_settings()
    row_id, carrier, payload = _reserve(db, invoice_id, claims, request, settings)
    try:
        tracking, pdf = carriers.create_shipment(carrier, payload, settings)
        pages = len(PdfReader(io.BytesIO(pdf)).pages)
        if not 1 <= pages <= 12 or len(pdf) > 8 * 1024 * 1024:
            raise carriers.CarrierUncertain("面单超出可处理范围，请联系管理员核实，勿重复建单。")
        status, error = "created", None
    except carriers.CarrierRejected as exc:
        status, error = "failed", str(exc)
    except Exception as exc:
        logger.warning("Carrier result uncertain id=%s type=%s", row_id, type(exc).__name__)
        print(f"[invoice_shipping] uncertain id={row_id} type={type(exc).__name__}", flush=True)
        status = "uncertain"
        error = "承运商可能已建单，请联系管理员按参考号核实，勿重复建单。"
    try:
        row = db.get(Shipment, row_id, with_for_update=True)
        row.status, row.error, row.updated_at = status, error, beijing_now()
        if status == "failed" and request.auto_declare:
            # On retry keep only codes the operator originally entered.
            row.request_data = {**row.request_data, "items": request.model_dump(mode="json")["items"]}
        if status == "created":
            row.tracking_no, row.label_pdf, row.page_count = tracking, pdf, pages
            if not row.sandbox:
                print_queue.enqueue(db, row, row.created_by, row.source_version)
        db.commit()
        if status == "created" and not settings.SHIPPING_SANDBOX:
            _register_tracking(db, row_id)
    except Exception:
        db.rollback()
        raise
    outcome = None
    if status == "created" and request.auto_declare:
        from app.invoice_shipping import auto_declaration
        try:
            outcome = auto_declaration.run(db, invoice_id, row_id, claims)
        except Exception as exc:
            logger.warning("Auto declaration unavailable shipment=%s type=%s", row_id, type(exc).__name__)
            outcome = {"shipment_id": row_id, "status": "unavailable", "issues": [],
                       "message": "运单已生成，请在申报单核对本票状态，勿重复建单或申报。"}
        finally:
            db.rollback()
    result = detail(db, invoice_id, claims)
    if result["auto_declare"]:
        result["auto_declaration"] = outcome
    return result


def _register_tracking(db, row_id):
    # Carrier acceptance and the print job must survive a failure in legacy tracking.
    try:
        _track(db, db.get(Shipment, row_id))
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("Tracking unavailable shipment=%d type=%s", row_id, type(exc).__name__)
        print(f"[invoice_shipping] tracking unavailable id={row_id} type={type(exc).__name__}", flush=True)
        db.get(Shipment, row_id).error = "已建单，自动登记跟踪失败，请按运单号核对物流记录。"
        db.commit()


def _issued(db, invoice_id, shipment_id, claims, *, write=False):
    invoice, actor = _authorize(db, invoice_id, claims, write=write)
    if write and (invoice.status in {"cancelled", "cancel_pending"} or invoice.commerce_status in {"cancelled", "closed"}):
        raise HTTPException(409, "订单正在取消、已取消或已关闭，不能补打。")
    query = select(Shipment).where(
        Shipment.id == shipment_id, Shipment.invoice_id == invoice_id, Shipment.status == "created",
        Shipment.customer_id == invoice.customer_id,
        Shipment.sandbox == get_settings().SHIPPING_SANDBOX,
    )
    row = db.scalar(query.with_for_update() if write else query)
    if not row:
        raise HTTPException(404, "没有可用面单")
    return row, actor, invoice


def label(db, invoice_id, shipment_id, claims, page=None):
    row, _, _ = _issued(db, invoice_id, shipment_id, claims)
    if page is not None and not 1 <= page <= row.page_count:
        raise HTTPException(404, "面单页码不存在")
    pdf = row.label_pdf
    db.rollback()
    if page is None:
        return pdf
    try:
        return render_preview(pdf, page)
    except PrintError as exc:
        raise HTTPException(502, "预览失败，请下载 PDF 查看。") from exc


def reprint(db, invoice_id, shipment_id, print_job_id, claims):
    row, actor, invoice = _issued(db, invoice_id, shipment_id, claims, write=True)
    if row.sandbox:
        raise HTTPException(409, "测试面单不可打印")
    last = db.scalar(select(PrintJob).where(PrintJob.shipment_id == row.id)
                     .order_by(PrintJob.id.desc()).limit(1).with_for_update())
    if not last or last.id != print_job_id:
        raise HTTPException(409, "打印记录已变化，请先查看最新结果。")
    if last.status in {"pending", "printing"}:
        raise HTTPException(409, "面单正在打印，请稍后查看")
    print_queue.enqueue(db, row, actor, edit_version(invoice))
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    return detail(db, invoice_id, claims)
