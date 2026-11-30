"""Internal DingTalk group and personal notices for new portal requests and issued PIs.

Business commands only enqueue a reference row in the same transaction. The
worker renders from current database state at send time, links only to the
authenticated Ark order page, and never auto-resends an uncertain delivery.
"""
import asyncio
import logging
import re
import secrets
from datetime import timedelta

import httpx
from sqlalchemy import and_, or_, select

from app.core.config import get_settings
from app.core.time import beijing_now
from app.portal.authority import lock_authority
from app.portal.configuration import employee_origin
from app.portal.errors import PortalError
from app.portal.mail_worker import LEASE_SECONDS, MAX_ATTEMPTS, RETRY_MINUTES, close_event, leased_event
from app.portal.models import CustomerAccess, OrderRequest, OutboxEvent, PortalAccessRequest

logger = logging.getLogger(__name__)
EVENT = "dingtalk_notice"
SALES_EVENT = "dingtalk_sales_notice"
SOURCES = {"access_request_submitted", "order_submitted", "order_invoice_created"}


def sales_enabled(settings=None):
    settings = settings or get_settings()
    if not (settings.DINGTALK_APP_KEY and settings.DINGTALK_APP_SECRET and settings.DINGTALK_AGENT_ID):
        return False
    try:
        employee_origin(settings)
    except ValueError:
        return False
    return True


def enqueue(db, source, request_id, now):
    if source not in SOURCES or not get_settings().PORTAL_DINGTALK_WEBHOOK_URL:
        return
    db.add(OutboxEvent(event_key=f"dingtalk:{source}:{request_id}", event_type=EVENT,
        aggregate_public_id=request_id, payload_json={"request_id": request_id, "source": source},
        next_attempt_at=now))


def enqueue_sales(db, request_id, now):
    """Independent of group webhooks and customer email notification switches."""
    if not sales_enabled():
        return
    db.add(OutboxEvent(event_key=f"dingtalk:sales:order_submitted:{request_id}", event_type=SALES_EVENT,
        aggregate_public_id=request_id,
        payload_json={"request_id": request_id, "source": "order_submitted", "channel": "sales"},
        next_attempt_at=now))


def prepare_sales(db, row):
    """Resolve the current authorized owner; snapshots never select a recipient."""
    from app.auth.models import ArkUser
    from app.portal import admin_service, notification_worker, order_queries
    if row.payload_json.get("source") != "order_submitted":
        return None
    _, access, order = notification_worker.scoped_order(db, row)
    user = db.get(ArkUser, access.sales_user_id, populate_existing=True)
    if user is None or not user.is_active or user.deleted_at is not None:
        return None
    recipient = (user.dingtalk_id or "").strip()
    # DingTalk interprets a comma as multiple recipients in userid_list.
    if not recipient or "," in recipient:
        return None
    actor = admin_service.employee_principal(db, user.id, "portal_order:read")
    # Even read_all/super_admin cannot turn this into notification fan-out or
    # bypass the current primary assignment check.
    if db.scalar(select(CustomerAccess.id).where(CustomerAccess.id == access.id,
            admin_service.employee_scope(actor))) is None:
        return None
    if db.scalar(order_queries.employee_query(db, actor).where(OrderRequest.id == order.id)) is None:
        return None
    link = employee_origin(get_settings()) + "/portal/orders?request=" + order.public_id
    title = "客户提交了新的下单请求"
    text = f"### {title}\n\n**请求号**：{_plain(order.public_no)}\n\n[在方舟查看订单]({link})"
    return recipient, title, text


def send_sales(user_id, title, text, sender=None):
    from app.dingtalk.work_notify import WorkNotifier
    # WorkNotifier's client creates/closes its AsyncClient within each request;
    # no loop-bound HTTP client survives this scheduler thread's asyncio.run.
    if sender is not None:
        return asyncio.run(sender.send_with_receipt(user_id, title, text))
    return asyncio.run(WorkNotifier().send_with_receipt(user_id, title, text, retry_definite_failures=True))


def claim(db, *, channel=None):
    now = beijing_now()
    event_type = SALES_EVENT if channel == "sales" else EVENT
    due = or_(and_(OutboxEvent.status == "pending", OutboxEvent.next_attempt_at <= now),
        and_(OutboxEvent.status == "sending", OutboxEvent.lease_until <= now))
    query = select(OutboxEvent).where(OutboxEvent.event_type == event_type, due)
    if db.scalar(select(OutboxEvent.id).where(OutboxEvent.event_type == event_type, due).limit(1)) is None:
        return None
    lock_authority(db, force=True)
    row = db.scalar(query.order_by(OutboxEvent.next_attempt_at, OutboxEvent.id).limit(1).with_for_update())
    if row is None:
        return None
    if row.status == "sending":
        # A previous worker may have delivered before losing its lease: never resend.
        close_event(row, "uncertain", "LEASE_LOST_DURING_SEND")
        return None
    if row.attempt_count >= MAX_ATTEMPTS:
        close_event(row, "dead", "ATTEMPTS_EXHAUSTED")
        return None
    row.status, row.attempt_count = "sending", row.attempt_count + 1
    row.lease_token, row.lease_until = secrets.token_hex(32), now + timedelta(seconds=LEASE_SECONDS)
    db.flush()
    return row.public_id, row.lease_token


def _plain(value):
    """Customer-entered text must not become Markdown links, mentions or headings."""
    return " ".join(re.sub(r"[\[\]()*_#>`!\\|@]", "", str(value or "")).split())[:120]


def _amounts(revision):
    if revision.total_amount is not None:
        return f"{revision.currency} {revision.total_amount:.2f}", None
    return f"{revision.currency} {revision.product_amount:.2f}（仅货款）", "运费待业务报价"


def _weight(records):
    weights = [record.unit_weight_grams * record.qty for record in records if record.unit_weight_grams is not None]
    if not weights:
        return "—"
    grams = sum(weights)
    text = f"{grams / 1000:.2f} kg" if grams >= 1000 else f"{grams.normalize():f} g"
    return text if len(weights) == len(records) else text + "（部分商品重量未知）"


def render(db, row):
    """Returns (title, markdown) or None when the order is gone or outside the site."""
    from app.customer.models import CustomerAccount
    from app.portal import order_queries
    from app.portal.models import Account
    if row.payload_json["source"] == "access_request_submitted":
        request = db.scalar(select(PortalAccessRequest).where(PortalAccessRequest.public_id == row.aggregate_public_id))
        if request is None:
            return None
        text = f"### 新客户门户账号申请\n\n**申请人**：{_plain(request.full_name)}\n\n**邮箱**：{_plain(request.email_display)}\n\n**电话**：{_plain(request.phone)}\n\n**下一步**：请在方舟「客户账号申请」中核对并绑定客户授权。\n\n> 申请尚未获得登录权限。"
        return "新客户门户账号申请", text
    order = db.scalar(select(OrderRequest).where(OrderRequest.public_id == row.aggregate_public_id)
        .execution_options(populate_existing=True))
    if order is None or row.payload_json.get("request_id") != order.public_id:
        return None
    access = db.get(CustomerAccess, order.access_id, populate_existing=True)
    customer = db.get(CustomerAccount, access.customer_id) if access else None
    company = _plain(customer.canonical_company_name or customer.display_name) if customer else "未知客户"
    account = db.get(Account, order.account_id)
    contact = _plain(account.contact_name) if account and account.contact_name else ""
    revision, records = order_queries.load_revision(db, order)
    total, note = _amounts(revision)
    link = employee_origin(get_settings()) + "/portal/orders?request=" + order.public_id
    payment = _plain((revision.payment_terms_snapshot or {}).get("method_label")
                     or (revision.payment_terms_snapshot or {}).get("code"))
    lines = [f"**客户**：{company}" + (f"（{contact}）" if contact else ""),
             f"**请求号**：{order.public_no}", f"**金额**：{total}", f"**总重量**：{_weight(records)}"]
    if payment:
        lines.append(f"**付款方式**：{payment}")
    if row.payload_json["source"] == "order_submitted":
        title = "门户新订单待审核"
        lines.append("**下一步**：" + (note or "核对后在方舟一键审核生成正式 PI"))
        button = "在方舟审核订单"
    else:
        from app.invoice.models import Invoice
        invoice = db.get(Invoice, order.invoice_id) if order.invoice_id else None
        title = "门户订单正式 PI 已生成"
        if invoice is not None:
            lines.insert(1, f"**PI 号**：{_plain(invoice.invoice_no)}")
        lines.append("**下一步**：客户已可在门户下载 PI，可在方舟下载 PI 并安排出库")
        button = "下载 PI / 查看订单"
    text = f"### {title}\n\n" + "\n\n".join(lines) + f"\n\n[{button}]({link})\n\n> 通知不代表锁货或收款。"
    return title, text


def send(title, text, sender=None):
    from app.dingtalk.webhook import WebhookSender
    settings = get_settings()
    notifier = sender or WebhookSender(settings.PORTAL_DINGTALK_WEBHOOK_URL, settings.PORTAL_DINGTALK_WEBHOOK_SECRET)
    return asyncio.run(notifier.send_markdown(title, text))


def run_once(session_factory, sender=None, *, channel=None):
    settings = get_settings()
    available = sales_enabled(settings) if channel == "sales" else bool(settings.PORTAL_DINGTALK_WEBHOOK_URL)
    if not settings.PORTAL_ENABLED or not available:
        return "disabled"
    if channel == "sales" and not settings.PORTAL_WRITES_ENABLED:
        return "disabled"
    with session_factory() as db:
        leased = claim(db, channel=channel)
        db.commit()
    if leased is None:
        return "idle"
    public_id, lease = leased
    personal = channel == "sales"
    prepare_failed = False
    row = None
    message = None
    try:
        with session_factory() as db:
            row = leased_event(db, public_id, lease)
            if row is not None:
                try:
                    message = prepare_sales(db, row) if personal else render(db, row)
                except PortalError as exc:
                    if exc.status >= 500:
                        raise
                    message = None  # Authority or evidence no longer permits disclosure.
                if message is None:
                    close_event(row, "cancelled", "NOTIFICATION_OBJECT_INVALID")
            db.commit()
    except Exception as exc:
        # No external send was attempted. Retrying cannot duplicate a delivery.
        prepare_failed = True
        logger.warning("Portal DingTalk preparation failed: type=%s", type(exc).__name__)
        print(f"[PORTAL] DingTalk preparation failed: type={type(exc).__name__}", flush=True)
    if not prepare_failed and message is None:
        return "cancelled" if row is not None else "lease_lost"
    from app.dingtalk.webhook import DingTalkWebhookError
    try:
        if prepare_failed:
            outcome, error = "retry", "DINGTALK_PREPARATION_FAILED"
        elif personal:
            receipt, _ = send_sales(*message, sender=sender)
            if receipt == "accepted":
                outcome, error = "sent", None
            elif receipt in {"rejected", "unconfigured"}:
                outcome, error = "retry", "DINGTALK_SEND_REJECTED"
            else:
                outcome, error = "uncertain", "DINGTALK_DELIVERY_UNCERTAIN"
        else:
            result = send(*message, sender=sender)
            outcome = "sent" if result.get("errcode") == 0 else "uncertain"
            error = None if outcome == "sent" else "UNEXPECTED_RESPONSE"
    except Exception as exc:
        definite = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)) or (
            isinstance(exc, DingTalkWebhookError) and not exc.delivery_uncertain)
        outcome, error = ("retry", "DINGTALK_SEND_FAILED") if definite else ("uncertain", "DINGTALK_DELIVERY_UNCERTAIN")
        # Never log exception text: network errors may contain the signed webhook URL.
        logger.warning("Portal DingTalk notice %s: type=%s", outcome, type(exc).__name__)
        print(f"[PORTAL] DingTalk notice {outcome}: type={type(exc).__name__}", flush=True)
    with session_factory() as db:
        row = leased_event(db, public_id, lease)
        if row is None:
            db.commit()
            return "lease_lost"
        if outcome in {"sent", "uncertain"} or row.attempt_count >= MAX_ATTEMPTS:
            close_event(row, outcome if outcome != "retry" else "dead", error)
        else:
            row.status, row.last_error_code = "pending", error
            row.next_attempt_at = beijing_now() + timedelta(minutes=RETRY_MINUTES[row.attempt_count - 1])
            row.lease_token = row.lease_until = None
        status = row.status
        db.commit()
    return status
