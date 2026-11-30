"""公海激活工作台：池内客户入册、七轮序列、人工审批与打卡、延误判定、升舱。

认领与资格门槛完全复用客户域 `claim_public_pool_customer`；本模块不写归属表。
"""

from __future__ import annotations

from datetime import date, timedelta
import hashlib
import logging

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.client_desk.calendar import is_workday, offset_workdays
from app.core.time import beijing_now, beijing_today
from app.customer.models import CustomerAccount, PublicPoolBatch
from app.customer.workflow_service import (
    CustomerWorkflowConflict,
    CustomerWorkflowNotFound,
    claim_public_pool_customer,
)
from app.sales_automation import public_pool_service
from app.sales_automation.service import ConflictError, NotFoundError, SalesAutomationError
from app.public_reactivation.models import (
    PublicReactivationAction,
    PublicReactivationItem,
    PublicReactivationStep,
)


STEP_COUNT = 7
# 轮次间隔（工作日）：设计稿未给出数值，此处为默认值，待业务确认。
STEP_INTERVAL_WORKDAYS = 3
# 设计稿 §7.2：超过计划日期 2 个工作日未打卡挂牌延误。
OVERDUE_GRACE_WORKDAYS = 2
# 单人公海认领配额：沿用客户域 claim 的配额入参，具体数值待运营确认。
UPGRADE_PER_USER_QUOTA = 60
CONTENT_MAX_CHARS = 4000
NOTE_MAX_CHARS = 1000
# 公海池的勿扰与资格口径：与 public_pool_service 一致，升舱必须使用同一作用域。
POOL_SCOPE_TYPE = "source"
POOL_SCOPE_REF_ID = "public_pool"

logger = logging.getLogger(__name__)


class ReactivationNotFound(LookupError):
    pass


class ReactivationForbidden(PermissionError):
    pass


class ReactivationConflict(ValueError):
    pass


def _hash_content(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _workday_offset(day: date, count: int) -> date:
    """工作日偏移；业务日历未覆盖的年份明确报冲突，不静默给错日期。"""
    try:
        return offset_workdays(day, count)
    except ValueError as exc:
        raise ReactivationConflict(f"业务日历未覆盖：{exc}") from exc


def _next_workday(day: date) -> date:
    while not is_workday(day):
        day += timedelta(days=1)
    return day


def _log(db: Session, item: PublicReactivationItem, action_type: str, actor_id: int | None,
         step: PublicReactivationStep | None = None, payload: dict | None = None) -> None:
    db.add(PublicReactivationAction(
        item_id=item.id,
        step_id=step.id if step is not None else None,
        action_type=action_type,
        actor_user_id=actor_id,
        payload=payload,
        occurred_at=beijing_now(),
    ))


def _item(db: Session, item_id: int, *, for_update: bool = False) -> PublicReactivationItem:
    query = db.query(PublicReactivationItem).filter(PublicReactivationItem.id == item_id)
    if for_update:
        query = query.with_for_update()
    row = query.one_or_none()
    if row is None:
        raise ReactivationNotFound("激活条目不存在")
    return row


def _owned_item(db: Session, item_id: int, actor_id: int, *, for_update: bool = False) -> PublicReactivationItem:
    row = _item(db, item_id, for_update=for_update)
    if row.owner_user_id != actor_id:
        raise ReactivationForbidden("只能操作自己负责的激活条目")
    return row


def _step(db: Session, step_id: int, *, for_update: bool = False) -> PublicReactivationStep:
    query = db.query(PublicReactivationStep).filter(PublicReactivationStep.id == step_id)
    if for_update:
        query = query.with_for_update()
    row = query.one_or_none()
    if row is None:
        raise ReactivationNotFound("序列轮次不存在")
    return row


def _lock_item_then_step(db: Session, step_id: int, actor_id: int):
    """统一锁顺序：先条目后轮次，与升舱路径一致，避免死锁。"""
    probe = _step(db, step_id)
    item = _owned_item(db, probe.item_id, actor_id, for_update=True)
    step = _step(db, step_id, for_update=True)
    return item, step


def _is_batch_member(db: Session, batch_id: int, customer_id: int) -> bool:
    """以批次快照为准：执行完成后持久化的 selected_customer_ids 才是该批次的入选名单。

    不能用研究任务反查：同一客户的活跃任务可能被其他批次复用，指向的 source_ref 不是本批次。
    """
    batch = db.query(PublicPoolBatch).filter(PublicPoolBatch.id == batch_id).one_or_none()
    if batch is None or batch.status != "completed":
        return False
    selected = (batch.selection_snapshot or {}).get("selected_customer_ids") or []
    return int(customer_id) in {int(value) for value in selected}


def enroll(db: Session, *, batch_id: int, customer_id: int, actor_id: int) -> PublicReactivationItem:
    """把公海批次内的客户加入激活工作台。同一批次同一客户幂等返回已有条目。"""
    existing = db.query(PublicReactivationItem).filter(
        PublicReactivationItem.batch_id == batch_id,
        PublicReactivationItem.customer_id == customer_id,
    ).one_or_none()
    if existing is not None:
        if existing.owner_user_id != actor_id:
            raise ReactivationForbidden("该客户已由其他同事负责激活")
        return existing
    if not _is_batch_member(db, batch_id, customer_id):
        raise ReactivationConflict("该客户不在指定公海批次中")
    row = PublicReactivationItem(
        batch_id=batch_id,
        customer_id=customer_id,
        owner_user_id=actor_id,
        status="待激活",
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        # 并发入册：另一方先提交，唯一约束命中，明确返回冲突而不是 500。
        db.rollback()
        raise ReactivationConflict("该客户正在被其他同事入册，请刷新后重试") from None
    _log(db, row, "enroll", actor_id, payload={"batch_id": batch_id})
    return row


def start_sequence(db: Session, *, item_id: int, actor_id: int, start_date: date) -> PublicReactivationItem:
    """生成七轮计划。轮次间隔按工作日顺延，日期只在此处确定一次。"""
    row = _owned_item(db, item_id, actor_id, for_update=True)
    if row.status != "待激活":
        raise ReactivationConflict("只有待激活的条目可以开始序列")
    now = beijing_now()
    first = _next_workday(start_date)
    for step_no in range(1, STEP_COUNT + 1):
        planned = _workday_offset(first, (step_no - 1) * STEP_INTERVAL_WORKDAYS)
        db.add(PublicReactivationStep(
            item_id=row.id,
            step_no=step_no,
            planned_date=planned,
            status="草稿",
            created_at=now,
            updated_at=now,
        ))
    row.status = "序列中"
    row.sequence_started_on = start_date
    db.flush()
    _log(db, row, "start_sequence", actor_id, payload={"start_date": start_date.isoformat()})
    return row


def approve_step(db: Session, *, step_id: int, actor_id: int, content: str) -> PublicReactivationStep:
    """审批草稿。改动正文后需重新审批；已打卡或已取消的轮次不可再审批。"""
    item, step = _lock_item_then_step(db, step_id, actor_id)
    if item.status != "序列中":
        raise ReactivationConflict("当前条目不在序列中")
    if step.status not in ("草稿", "已审批", "延误"):
        raise ReactivationConflict(f"当前轮次状态为{step.status}，不能审批")
    text = (content or "").strip()
    if not text:
        raise ReactivationConflict("草稿正文不能为空")
    if len(text) > CONTENT_MAX_CHARS:
        raise ReactivationConflict(f"草稿正文不能超过{CONTENT_MAX_CHARS}字")
    now = beijing_now()
    step.content = text
    step.content_hash = _hash_content(text)
    step.approved_by = actor_id
    step.approved_at = now
    step.status = "已审批"
    step.updated_at = now
    db.flush()
    _log(db, item, "approve", actor_id, step=step, payload={"content_hash": step.content_hash})
    return step


def check_in(db: Session, *, step_id: int, actor_id: int, note: str | None = None) -> PublicReactivationStep:
    """人工打卡：只记录已联系，不触发任何外发。"""
    item, step = _lock_item_then_step(db, step_id, actor_id)
    if item.status != "序列中":
        raise ReactivationConflict("当前条目不在序列中")
    if step.approved_at is None or step.status not in ("已审批", "延误"):
        raise ReactivationConflict("只有已审批的轮次可以打卡")
    # 备注是人工自由文本，可能含姓名、电话、邮箱；只校验长度，不写入操作日志。
    text = (note or "").strip()
    if len(text) > NOTE_MAX_CHARS:
        raise ReactivationConflict(f"打卡备注不能超过{NOTE_MAX_CHARS}字")
    now = beijing_now()
    step.status = "已打卡"
    step.checked_in_by = actor_id
    step.checked_in_at = now
    step.updated_at = now
    db.flush()
    _log(db, item, "check_in", actor_id, step=step, payload={"has_note": bool(text)})
    return step


def mark_overdue(db: Session, *, today: date | None = None) -> int:
    """挂牌延误：计划日期加 2 个工作日仍未打卡的草稿或已审批轮次，改为延误。系统动作，无执行人。"""
    today = today or beijing_today()
    candidates = db.query(PublicReactivationStep).filter(
        PublicReactivationStep.status.in_(("草稿", "已审批")),
    ).with_for_update().all()
    changed = 0
    now = beijing_now()
    for step in candidates:
        try:
            cutoff = offset_workdays(step.planned_date, OVERDUE_GRACE_WORKDAYS)
        except ValueError as exc:
            # 单条日历缺失不能中止整批扫描；记录后跳过，待补日历再判定。
            logger.warning("public_reactivation overdue skipped step=%s: %s", step.id, exc)
            print(f"public_reactivation overdue skipped step={step.id}: {exc}", flush=True)
            continue
        if today <= cutoff:
            continue
        step.status = "延误"
        step.updated_at = now
        item = _item(db, step.item_id)
        _log(db, item, "overdue", None, step=step, payload={"planned_date": step.planned_date.isoformat()})
        changed += 1
    db.flush()
    return changed


def upgrade(db: Session, *, item_id: int, actor_id: int) -> PublicReactivationItem:
    """客户已回复：经客户域认领流程升入私海，并取消未打卡的剩余轮次。

    资格、勿扰、配额、商机归属冲突等规则全部由客户域认领函数判定；这里只映射错误。
    """
    row = _owned_item(db, item_id, actor_id, for_update=True)
    if row.status != "序列中":
        raise ReactivationConflict("只有序列中的条目可以升舱")
    try:
        assignment = claim_public_pool_customer(
            db,
            customer_id=row.customer_id,
            claimant_user_id=actor_id,
            operated_by=actor_id,
            scope_type=POOL_SCOPE_TYPE,
            scope_ref_id=POOL_SCOPE_REF_ID,
            allowed_user_ids={actor_id},
            per_user_quota=UPGRADE_PER_USER_QUOTA,
        )
    except CustomerWorkflowNotFound as exc:
        raise ReactivationNotFound("客户不存在或已合并") from exc
    except CustomerWorkflowConflict as exc:
        raise ReactivationConflict(str(exc)) from exc

    now = beijing_now()
    remaining = db.query(PublicReactivationStep).filter(
        PublicReactivationStep.item_id == row.id,
        PublicReactivationStep.status.in_(("草稿", "已审批", "延误")),
    ).with_for_update().all()
    for step in remaining:
        step.status = "已取消"
        step.updated_at = now
    row.status = "已升舱"
    row.claim_assignment_id = assignment.id
    row.upgraded_at = now
    row.updated_at = now
    db.flush()
    _log(db, row, "cancel_remaining", actor_id, payload={"cancelled_steps": len(remaining)})
    _log(db, row, "upgrade", actor_id, payload={"claim_assignment_id": assignment.id})
    return row


MANUAL_REVIEW_POLICY = "public_reactivation_manual_v1"
OVERDUE_LIST_LIMIT = 50
ITEM_STATUSES = ("待激活", "序列中", "已升舱")


def record_manual_qualification(
    db: Session,
    *,
    item_id: int,
    actor_id: int,
    decision_request_key: str,
    reason_text: str | None = None,
) -> None:
    """试点阶段的人工资格复核：复用客户域资格复核写入口，结论为 approved + qualified，
    范围与认领一致（source/public_pool）。认领函数随后读取这条当前复核。

    复核人由路由层用 sales_automation:admin 限定，不要求是条目负责人。
    幂等键由客户端生成，重复提交同一键返回同一结果。
    """
    row = _item(db, item_id, for_update=True)
    if row.status not in ("待激活", "序列中"):
        raise ReactivationConflict("只有待激活或序列中的条目可以记录资格复核")
    text = (reason_text or "").strip() or None
    if text is not None and len(text) > NOTE_MAX_CHARS:
        raise ReactivationConflict(f"复核说明不能超过{NOTE_MAX_CHARS}字")
    current = public_pool_service.current_qualification(
        db, row.customer_id, POOL_SCOPE_TYPE, POOL_SCOPE_REF_ID,
    )
    try:
        public_pool_service.submit_qualification_review(
            db,
            customer_id=row.customer_id,
            review_source="manual",
            source_ref_id=None,
            decision="approved",
            reason_code="qualified",
            scope_type=POOL_SCOPE_TYPE,
            scope_ref_id=POOL_SCOPE_REF_ID,
            policy_version=MANUAL_REVIEW_POLICY,
            review_snapshot={"schema_version": MANUAL_REVIEW_POLICY, "item_id": row.id},
            decision_request_key=decision_request_key,
            reviewed_by=actor_id,
            expected_current_review_id=current.id if current is not None else None,
            reason_text=text,
        )
    except (SalesAutomationError, ConflictError, NotFoundError) as exc:
        raise ReactivationConflict(str(exc)) from exc
    _log(db, row, "manual_qualify", actor_id, payload={"decision": "approved", "reason_code": "qualified"})


def overview(db: Session, *, actor_id: int) -> dict:
    """当前用户的工作台概览：各状态条目数，以及自己名下已延误的轮次。"""
    counts = {status: 0 for status in ITEM_STATUSES}
    rows = db.query(PublicReactivationItem.status, func.count(PublicReactivationItem.id)).filter(
        PublicReactivationItem.owner_user_id == actor_id,
    ).group_by(PublicReactivationItem.status).all()
    for status, count in rows:
        counts[status] = int(count)
    overdue = db.query(PublicReactivationStep, PublicReactivationItem.customer_id).join(
        PublicReactivationItem, PublicReactivationItem.id == PublicReactivationStep.item_id,
    ).filter(
        PublicReactivationItem.owner_user_id == actor_id,
        PublicReactivationStep.status == "延误",
    ).order_by(PublicReactivationStep.planned_date).limit(OVERDUE_LIST_LIMIT).all()
    return {
        "status_counts": counts,
        "overdue_total": db.query(func.count(PublicReactivationStep.id)).join(
            PublicReactivationItem, PublicReactivationItem.id == PublicReactivationStep.item_id,
        ).filter(
            PublicReactivationItem.owner_user_id == actor_id,
            PublicReactivationStep.status == "延误",
        ).scalar() or 0,
        "overdue_steps": [
            {"item_id": step.item_id, "customer_id": customer_id, "step_no": step.step_no,
             "planned_date": step.planned_date.isoformat()}
            for step, customer_id in overdue
        ],
    }


def list_completed_batches(db: Session, *, limit: int = 30) -> list[dict]:
    """可入册的批次：已完成的公海批次，按批次日期倒序。"""
    rows = db.query(PublicPoolBatch).filter(
        PublicPoolBatch.status == "completed",
    ).order_by(PublicPoolBatch.id.desc()).limit(limit).all()
    return [{"batch_id": row.id, "batch_date": row.batch_date.isoformat()} for row in rows]


def batch_members(db: Session, *, batch_id: int, actor_id: int) -> list[dict]:
    """批次快照中入选的客户及名称。只返回统一ID与显示名称，不含联系方式。"""
    batch = db.query(PublicPoolBatch).filter(PublicPoolBatch.id == batch_id).one_or_none()
    if batch is None:
        raise ReactivationNotFound("批次不存在")
    if batch.status != "completed":
        raise ReactivationConflict("批次尚未完成")
    ids = [int(value) for value in (batch.selection_snapshot or {}).get("selected_customer_ids") or []]
    if not ids:
        return []
    names = dict(db.query(CustomerAccount.id, CustomerAccount.display_name).filter(
        CustomerAccount.id.in_(ids),
    ).all())
    enrolled = {
        row.customer_id: row.owner_user_id
        for row in db.query(PublicReactivationItem).filter(
            PublicReactivationItem.batch_id == batch_id,
            PublicReactivationItem.customer_id.in_(ids),
        ).all()
    }
    return [
        {
            "customer_id": customer_id,
            "display_name": names.get(customer_id) or f"客户 {customer_id}",
            "enrolled_by_me": enrolled.get(customer_id) == actor_id,
            "enrolled": customer_id in enrolled,
        }
        for customer_id in ids
    ]


def list_items(db: Session, *, actor_id: int, batch_id: int | None, status: str | None,
               page: int, page_size: int) -> tuple[list[PublicReactivationItem], int]:
    query = db.query(PublicReactivationItem).filter(PublicReactivationItem.owner_user_id == actor_id)
    if batch_id is not None:
        query = query.filter(PublicReactivationItem.batch_id == batch_id)
    if status:
        query = query.filter(PublicReactivationItem.status == status)
    total = query.count()
    rows = query.order_by(PublicReactivationItem.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return rows, total


def get_item(db: Session, *, item_id: int, actor_id: int) -> tuple[PublicReactivationItem, list[PublicReactivationStep]]:
    row = _owned_item(db, item_id, actor_id)
    steps = db.query(PublicReactivationStep).filter(
        PublicReactivationStep.item_id == row.id,
    ).order_by(PublicReactivationStep.step_no).all()
    return row, steps


__all__ = [
    "STEP_COUNT",
    "ReactivationConflict",
    "ReactivationForbidden",
    "ReactivationNotFound",
    "approve_step",
    "check_in",
    "enroll",
    "get_item",
    "list_items",
    "mark_overdue",
    "batch_members",
    "list_completed_batches",
    "overview",
    "record_manual_qualification",
    "start_sequence",
    "upgrade",
]
