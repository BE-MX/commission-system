"""设计预约 — API 路由"""

import logging
import uuid
from sqlalchemy import func, select
from datetime import date, datetime
from app.core.time import beijing_now
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Query, File, UploadFile, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse
from app.core.list_sort import apply_list_sort
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.response import ok
from app.design.request_service import update_task_remark
from app.auth.dependencies import require_permission, require_any_permission
from app.design import service
from app.design.schemas import (
    DesignRequestCreate,
    DesignRequestAudit,
    DesignRequestAction,
    TaskReschedule,
    TaskRemarkUpdate,
    UnavailableDateCreate,
    CapacityUpdate,
    ModeUpdate,
)
from app.design.models import (
    DesignScheduleRequest, DesignScheduleTask, DesignAuditLog,
    DesignUnavailableDate, DesignDesigner, DesignRequestAttachment,
)
from app.design.notifications import (
    _fmt_schedule_date,
    _translate_dict_fields,
    _get_designer_name,
    _notify_audit_needed,
    _notify_design_dept,
    _notify_audit_result,
    _notify_action_to_applicant,
    _notify_confirm_to_designer,
    _notify_reschedule_designer_changed,
    _notify_reschedule_date_changed,
)
from app.customer_media import service as customer_media_service
from app.customer_media.access import require_permission as require_live_permission


logger = logging.getLogger("design")

# 附件上传目录
UPLOAD_DIR = Path(__file__).resolve().parent.parent.parent / "uploads" / "design"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# 单个文件最大 20MB
MAX_FILE_SIZE = 20 * 1024 * 1024
# 单个预约单最多 10 个附件
MAX_ATTACHMENTS_PER_REQUEST = 10

router = APIRouter()


# ── 申请单 CRUD ───────────────────────────────────────────


@router.post("/requests")
def create_request(
    data: DesignRequestCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_live_permission('design:write')),
):
    """提交设计预约申请"""
    try:
        user_id, user_name, _ = customer_media_service.user_identity(db, _user)
        customer = customer_media_service.validate_customer_access(db, _user, data.customer_id, booking_scope=True)
    except customer_media_service.CustomerMediaForbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except customer_media_service.CustomerMediaConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    data = data.model_copy(update={
        "customer_name": customer["name"],
        "salesperson_id": user_id,
        "salesperson_name": user_name,
        "operator_id": user_id,
        "operator_name": user_name,
        "operator_role": "salesperson",
    })
    result = service.create_request(
        db, data, data.operator_id, data.operator_name, data.operator_role
    )

    # 触发钉钉通知
    req_status = result.get("data", {}).get("status")
    level_label, type_label, props_label = _translate_dict_fields(
        db, data.customer_level or "", data.shoot_type or "", data.props_requirement or "",
    )
    preferred_name = _get_designer_name(db, data.preferred_designer_id) or "随机分配"
    notify_kwargs = dict(
        request_no=result["data"]["request_no"],
        salesperson_name=data.salesperson_name or data.operator_name,
        customer_name=data.customer_name,
        customer_level=level_label,
        shoot_type=type_label,
        props_requirement=props_label,
        schedule_date=_fmt_schedule_date(
            data.expect_start_date, data.expect_end_date,
            data.expect_start_period, data.expect_end_period,
        ),
        priority=data.priority or "normal",
        remark=data.remark or "",
        preferred_designer=preferred_name,
    )

    if req_status == "pending_audit":
        # 有冲突 → 通知主管审批
        background_tasks.add_task(
            _notify_audit_needed,
            conflict=result["data"].get("conflict"),
            **notify_kwargs,
        )
    elif req_status == "pending_design":
        # 无冲突 → 直接通知设计部
        background_tasks.add_task(
            _notify_design_dept,
            source="直接提交",
            **notify_kwargs,
        )

    return result


@router.get("/requests")
def list_requests(
    status: Optional[str] = Query(None),
    salesperson_id: Optional[int] = Query(None),
    salesperson_name: Optional[str] = Query(None, description="业务员姓名模糊匹配"),
    shoot_type: Optional[str] = Query(None, description="拍摄类型 code，逗号分隔多值匹配"),
    keyword: Optional[str] = Query(None),
    expect_start_date: Optional[str] = Query(None, description="期望开始日期 >=，格式 YYYY-MM-DD"),
    expect_end_date: Optional[str] = Query(None, description="期望开始日期 <=，格式 YYYY-MM-DD"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_field: str = Query("created_at"),
    sort_order: str = Query("desc"),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """查询申请单列表"""
    query = db.query(DesignScheduleRequest).filter(
        DesignScheduleRequest.deleted_at.is_(None),
    )
    if status:
        q_statuses = [s.strip() for s in status.split(",") if s.strip()]
        if len(q_statuses) == 1:
            query = query.filter(DesignScheduleRequest.status == q_statuses[0])
        elif q_statuses:
            query = query.filter(DesignScheduleRequest.status.in_(q_statuses))
    if salesperson_id:
        query = query.filter(DesignScheduleRequest.salesperson_id == salesperson_id)
    if salesperson_name:
        query = query.filter(DesignScheduleRequest.salesperson_name.like(f"%{salesperson_name}%"))
    if shoot_type:
        # 拍摄类型是逗号分隔存储，用 LIKE 匹配任一值
        from sqlalchemy import or_
        st_codes = [c.strip() for c in shoot_type.split(",") if c.strip()]
        if st_codes:
            st_conditions = [DesignScheduleRequest.shoot_type.like(f"%{c}%") for c in st_codes]
            query = query.filter(or_(*st_conditions))
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(
            (DesignScheduleRequest.customer_name.like(like))
            | (DesignScheduleRequest.request_no.like(like))
            | (DesignScheduleRequest.salesperson_name.like(like))
        )
    if expect_start_date:
        from datetime import date as _date
        query = query.filter(DesignScheduleRequest.expect_start_date >= _date.fromisoformat(expect_start_date))
    if expect_end_date:
        from datetime import date as _date
        query = query.filter(DesignScheduleRequest.expect_start_date <= _date.fromisoformat(expect_end_date))

    total = query.count()
    # Rescheduling updates the task's designer, while legacy requests may only have an assignment on the request.
    task_designer_id = (
        select(DesignScheduleTask.designer_id)
        .where(DesignScheduleTask.request_id == DesignScheduleRequest.id)
        .order_by(DesignScheduleTask.id.desc())
        .limit(1)
        .correlate(DesignScheduleRequest)
        .scalar_subquery()
    )
    query = query.outerjoin(
        DesignDesigner,
        DesignDesigner.id == func.coalesce(task_designer_id, DesignScheduleRequest.assigned_designer_id),
    )
    SORT_MAP = {
        "request_no": DesignScheduleRequest.request_no,
        "assigned_designer_name": DesignDesigner.name,
        "customer_name": DesignScheduleRequest.customer_name,
        "salesperson_name": DesignScheduleRequest.salesperson_name,
        "expect_start_date": DesignScheduleRequest.expect_start_date,
        "priority": DesignScheduleRequest.priority,
        "created_at": DesignScheduleRequest.created_at,
        "status": DesignScheduleRequest.status,
        "customer_level": DesignScheduleRequest.customer_level,
        "shoot_type": DesignScheduleRequest.shoot_type,
        "remark": DesignScheduleRequest.remark,
        "conflict_detail": DesignScheduleRequest.conflict_detail,
        "attachments": db.query(func.count(DesignRequestAttachment.id)).filter(DesignRequestAttachment.request_id == DesignScheduleRequest.id).correlate(DesignScheduleRequest).scalar_subquery(),
    }
    query = apply_list_sort(query, sort_field, sort_order, SORT_MAP,
        default=(DesignScheduleRequest.created_at.desc(),), tie_breakers=(DesignScheduleRequest.id.asc(),))

    items = query.add_columns(DesignDesigner.name).offset(
        (page - 1) * page_size
    ).limit(page_size).all()

    return {
        "code": 200,
        "message": "ok",
        "data": {
            "total": total,
            "items": [
                {
                    "id": r.id,
                    "request_no": r.request_no,
                    "customer_name": r.customer_name,
                    "customer_id": r.customer_id,
                    "customer_level": r.customer_level,
                    "salesperson_id": r.salesperson_id,
                    "salesperson_name": r.salesperson_name,
                    "shoot_type": r.shoot_type,
                    "expect_start_date": r.expect_start_date.isoformat() if r.expect_start_date else None,
                    "expect_start_period": r.expect_start_period,
                    "expect_end_date": r.expect_end_date.isoformat() if r.expect_end_date else None,
                    "expect_end_period": r.expect_end_period,
                    "priority": r.priority,
                    "remark": r.remark,
                    "status": r.status,
                    "conflict_detail": r.conflict_detail,
                    "assigned_designer_id": r.assigned_designer_id,
                    "assigned_designer_name": assigned_designer_name,
                    "props_requirement": r.props_requirement,
                    "preferred_designer_id": r.preferred_designer_id,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "updated_at": r.updated_at.isoformat() if r.updated_at else None,
                }
                for r, assigned_designer_name in items
            ],
        },
    }


@router.get("/requests/{request_id}")
def get_request(
    request_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """查询申请单详情"""
    req = db.query(DesignScheduleRequest).filter(
        DesignScheduleRequest.id == request_id,
        DesignScheduleRequest.deleted_at.is_(None),
    ).first()
    if not req:
        raise ValueError("申请单不存在")

    return {
        "code": 200,
        "message": "ok",
        "data": {
            "id": req.id,
            "request_no": req.request_no,
            "customer_name": req.customer_name,
            "customer_id": req.customer_id,
            "customer_level": req.customer_level,
            "salesperson_id": req.salesperson_id,
            "salesperson_name": req.salesperson_name,
            "shoot_type": req.shoot_type,
            "shoot_type_remark": req.shoot_type_remark,
            "props_requirement": req.props_requirement,
            "expect_start_date": req.expect_start_date.isoformat() if req.expect_start_date else None,
            "expect_start_period": req.expect_start_period,
            "expect_end_date": req.expect_end_date.isoformat() if req.expect_end_date else None,
            "expect_end_period": req.expect_end_period,
            "priority": req.priority,
            "remark": req.remark,
            "preferred_designer_id": req.preferred_designer_id,
            "status": req.status,
            "conflict_detail": req.conflict_detail,
            "assigned_designer_id": req.assigned_designer_id,
            "actual_start_date": req.actual_start_date.isoformat() if req.actual_start_date else None,
            "actual_start_period": req.actual_start_period,
            "actual_end_date": req.actual_end_date.isoformat() if req.actual_end_date else None,
            "actual_end_period": req.actual_end_period,
            "created_at": req.created_at.isoformat() if req.created_at else None,
            "updated_at": req.updated_at.isoformat() if req.updated_at else None,
            "tasks": [
                {
                    "id": t.id,
                    "task_no": t.task_no,
                    "designer_id": t.designer_id,
                    "task_name": t.task_name,
                    "plan_start_date": t.plan_start_date.isoformat() if t.plan_start_date else None,
                    "plan_start_period": t.plan_start_period,
                    "plan_end_date": t.plan_end_date.isoformat() if t.plan_end_date else None,
                    "plan_end_period": t.plan_end_period,
                    "status": t.status,
                }
                for t in req.tasks
            ],
        },
    }


@router.post("/requests/{request_id}/audit")
def audit_request(
    request_id: int,
    data: DesignRequestAudit,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:audit')),
):
    """主管审批申请单"""
    user_id, user_name, _ = customer_media_service.user_identity(db, _user)
    data = data.model_copy(update={
        "operator_id": user_id,
        "operator_name": user_name,
        "operator_role": "supervisor",
    })
    result = service.audit_request(db, request_id, data, data.operator_id, data.operator_name)

    # 审批完成后通知申请人
    background_tasks.add_task(
        _notify_audit_result,
        request_id=request_id,
        action=data.action,
        comment=data.comment,
    )

    return result


@router.post("/requests/{request_id}/action")
def action_request(
    request_id: int,
    data: DesignRequestAction,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:manage')),
):
    """执行申请单动作（confirm/start/complete/cancel）"""
    user_id, user_name, _ = customer_media_service.user_identity(db, _user)
    data = data.model_copy(update={
        "operator_id": user_id,
        "operator_name": user_name,
        "operator_role": "design_staff",
    })
    result = service.action_request(
        db, request_id, data, data.operator_id, data.operator_name, data.operator_role
    )

    # 状态变更通知申请人
    if data.action in ("confirm", "start", "complete"):
        background_tasks.add_task(
            _notify_action_to_applicant,
            request_id=request_id,
            action=data.action,
        )

    # 确认排期 → 同时通知被指派的设计师
    if data.action == "confirm":
        background_tasks.add_task(
            _notify_confirm_to_designer,
            request_id=request_id,
        )

    return result


# 动作 → 通知标题映射


@router.put("/tasks/{task_id}/remark")
def edit_task_remark(
    task_id: int,
    data: TaskRemarkUpdate,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:write', 'design:manage')),
):
    update_task_remark(db, task_id, data.remark)
    return ok(message="备注已更新")


@router.put("/requests/{request_id}/remark")
def update_request_remark(
    request_id: int,
    data: dict,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:write', 'design:manage')),
):
    """修改预约单备注"""
    result = service.update_request_remark(
        db, request_id, data.get("remark"), data.get("operator_id", 1), data.get("operator_name", "管理员")
    )
    return result


@router.put("/requests/{request_id}/shoot-type")
def update_request_shoot_type(
    request_id: int,
    data: dict,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:write', 'design:manage')),
):
    """修改预约单拍摄类型"""
    result = service.update_request_shoot_type(
        db, request_id, data.get("shoot_type", ""), data.get("operator_id", 1), data.get("operator_name", "管理员")
    )
    return result


@router.put("/tasks/{task_id}/shoot-type")
def update_task_shoot_type(
    task_id: int,
    data: dict,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:write', 'design:manage')),
):
    """修改任务拍摄类型"""
    result = service.update_task_shoot_type(
        db, task_id, data.get("shoot_type", ""), data.get("operator_id", 1), data.get("operator_name", "管理员")
    )
    return result


@router.put("/requests/{request_id}/expect-date")
def update_expect_date(
    request_id: int,
    data: dict,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:write')),
):
    """修改待确认任务的期望日期"""
    req = db.query(DesignScheduleRequest).filter(
        DesignScheduleRequest.id == request_id,
        DesignScheduleRequest.deleted_at.is_(None),
    ).first()
    if not req:
        return {"code": 404, "message": "预约单不存在", "data": None}
    if req.status != "pending_design":
        return {"code": 400, "message": "只有待排期状态的预约单可以修改期望日期", "data": None}

    from datetime import date as _date
    req.expect_start_date = _date.fromisoformat(data["expect_start_date"])
    req.expect_start_period = data.get("expect_start_period", "am")
    req.expect_end_date = _date.fromisoformat(data["expect_end_date"])
    req.expect_end_period = data.get("expect_end_period", "pm")
    req.updated_at = beijing_now()
    db.commit()

    return {"code": 200, "message": "期望日期已更新", "data": None}


# ── 定时任务手动触发 ──────────────────────────────────────


@router.post("/scan-shoot-reminders")
async def trigger_scan_shoot_reminders(
    _user: dict = Depends(require_permission('design:manage')),
):
    """手动触发"今日拍摄提醒"扫描，立即执行一次定时任务逻辑"""
    from app.design.scheduler import check_today_shoot_reminders
    try:
        await check_today_shoot_reminders()
        return {"code": 200, "message": "扫描已完成", "data": None}
    except Exception as e:
        logger.exception("手动触发拍摄提醒扫描失败")
        return {"code": 500, "message": f"扫描失败: {e}", "data": None}


# ── 甘特图 ────────────────────────────────────────────────


@router.get("/gantt")
def get_gantt(
    start_date: date = Query(...),
    end_date: date = Query(...),
    designer_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """获取甘特图数据"""
    return service.get_gantt_data(db, start_date, end_date, designer_id)


# ── 任务管理 ──────────────────────────────────────────────


@router.get("/tasks")
def list_tasks(
    designer_id: Optional[int] = Query(None),
    salesperson_name: Optional[str] = Query(None, description="业务员姓名模糊匹配"),
    shoot_type: Optional[str] = Query(None, description="拍摄类型 code，逗号分隔多值匹配"),
    plan_start_date: Optional[str] = Query(None, description="计划开始日期 >=，格式 YYYY-MM-DD"),
    plan_end_date: Optional[str] = Query(None, description="计划开始日期 <=，格式 YYYY-MM-DD"),
    status: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_field: str = Query("created_at"),
    sort_order: str = Query("desc"),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """查询任务列表"""
    from sqlalchemy.orm import joinedload
    query = db.query(DesignScheduleTask).options(
        joinedload(DesignScheduleTask.request)
    )
    if designer_id:
        query = query.filter(DesignScheduleTask.designer_id == designer_id)
    if salesperson_name:
        query = query.filter(DesignScheduleTask.salesperson_name.like(f"%{salesperson_name}%"))
    if shoot_type:
        from sqlalchemy import or_
        st_codes = [c.strip() for c in shoot_type.split(",") if c.strip()]
        if st_codes:
            st_conditions = [DesignScheduleTask.shoot_type.like(f"%{c}%") for c in st_codes]
            query = query.filter(or_(*st_conditions))
    if plan_start_date:
        from datetime import date as _date
        query = query.filter(DesignScheduleTask.plan_start_date >= _date.fromisoformat(plan_start_date))
    if plan_end_date:
        from datetime import date as _date
        query = query.filter(DesignScheduleTask.plan_start_date <= _date.fromisoformat(plan_end_date))
    if status:
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        if len(statuses) == 1:
            query = query.filter(DesignScheduleTask.status == statuses[0])
        elif statuses:
            query = query.filter(DesignScheduleTask.status.in_(statuses))

    SORT_MAP = {
        "task_no": DesignScheduleTask.task_no,
        "customer_name": DesignScheduleTask.customer_name,
        "salesperson_name": DesignScheduleTask.salesperson_name,
        "plan_start_date": DesignScheduleTask.plan_start_date,
        "plan_end_date": DesignScheduleTask.plan_end_date,
        "created_at": DesignScheduleTask.created_at,
        "status": DesignScheduleTask.status,
        "shoot_type": DesignScheduleTask.shoot_type,
        "priority": DesignScheduleTask.priority,
        "remark": DesignScheduleTask.remark,
        "designer_name": db.query(DesignDesigner.name).filter(DesignDesigner.id == DesignScheduleTask.designer_id).correlate(DesignScheduleTask).scalar_subquery(),
    }
    query = apply_list_sort(query, sort_field, sort_order, SORT_MAP,
        default=(DesignScheduleTask.created_at.desc(),), tie_breakers=(DesignScheduleTask.id.asc(),))

    total = query.count()
    items = query.offset(
        (page - 1) * page_size
    ).limit(page_size).all()

    return {
        "code": 200,
        "message": "ok",
        "data": {
            "total": total,
            "items": [
                {
                    "id": t.id,
                    "request_id": t.request_id,
                    "task_no": t.task_no,
                    "designer_id": t.designer_id,
                    "task_name": t.task_name,
                    "customer_name": t.customer_name,
                    "customer_id": t.customer_id,
                    "salesperson_name": t.salesperson_name,
                    "shoot_type": t.shoot_type,
                    "priority": t.priority,
                    "plan_start_date": t.plan_start_date.isoformat() if t.plan_start_date else None,
                    "plan_start_period": t.plan_start_period,
                    "plan_end_date": t.plan_end_date.isoformat() if t.plan_end_date else None,
                    "plan_end_period": t.plan_end_period,
                    "actual_start_date": t.actual_start_date.isoformat() if t.actual_start_date else None,
                    "actual_start_period": t.actual_start_period,
                    "actual_end_date": t.actual_end_date.isoformat() if t.actual_end_date else None,
                    "actual_end_period": t.actual_end_period,
                    "status": t.status,
                    "remark": t.remark,
                    "request_remark": t.request.remark if t.request else None,
                    "created_at": t.created_at.isoformat() if t.created_at else None,
                    "updated_at": t.updated_at.isoformat() if t.updated_at else None,
                }
                for t in items
            ],
        },
    }


@router.put("/tasks/{task_id}/reschedule")
def reschedule_task(
    task_id: int,
    data: TaskReschedule,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:manage')),
):
    """任务改期"""
    result = service.reschedule_task(db, task_id, data, data.operator_id, data.operator_name)
    d = result.get("data", {})

    # 设计师变更 → 通知新设计师
    if d.get("old_designer_id") != d.get("new_designer_id"):
        background_tasks.add_task(
            _notify_reschedule_designer_changed,
            task_id=d.get("task_id"),
            new_designer_id=d.get("new_designer_id"),
        )

    # 日期变更 → 通知设计师 + 申请人
    old_start = d.get("old_start")
    new_start = d.get("new_start")
    if old_start != new_start or d.get("old_end") != d.get("new_end"):
        background_tasks.add_task(
            _notify_reschedule_date_changed,
            task_id=d.get("task_id"),
            new_start=d.get("new_start"),
            new_start_period=d.get("new_start_period"),
            new_end=d.get("new_end"),
            new_end_period=d.get("new_end_period"),
            comment=data.comment,
        )

    return result


# ── 不可用日期 ────────────────────────────────────────────


@router.get("/unavailable-dates")
def list_unavailable_dates(
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """查询不可用日期"""
    query = db.query(DesignUnavailableDate)
    if start_date:
        query = query.filter(DesignUnavailableDate.date >= start_date)
    if end_date:
        query = query.filter(DesignUnavailableDate.date <= end_date)

    rows = query.order_by(DesignUnavailableDate.date).all()
    return {
        "code": 200,
        "message": "ok",
        "data": [
            {
                "id": r.id,
                "date": r.date.isoformat(),
                "period": r.period,
                "reason": r.reason,
                "created_by": r.created_by,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


@router.post("/unavailable-dates")
def create_unavailable_dates(
    data: UnavailableDateCreate,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:manage')),
):
    """批量设置不可用日期"""
    return service.create_unavailable_dates(db, data, data.operator_id, data.operator_name)


@router.delete("/unavailable-dates/{date_str}")
def delete_unavailable_date(
    date_str: str,
    period: Optional[str] = Query(None),
    operator_id: int = Query(1),
    operator_name: str = Query("管理员"),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:manage')),
):
    """删除不可用日期"""
    return service.delete_unavailable_date(db, date_str, operator_id, operator_name, period=period)


# ── 容量配置 ──────────────────────────────────────────────


@router.get("/capacity")
def get_capacity(
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """获取容量配置"""
    return {"code": 200, "message": "ok", "data": service.get_capacity(db)}


@router.put("/capacity")
def update_capacity(
    data: CapacityUpdate,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:manage')),
):
    """更新容量配置"""
    return service.update_capacity(db, data, data.operator_id, data.operator_name)


# ── 冲突检测 ──────────────────────────────────────────────


@router.get("/conflict-check")
def conflict_check(
    start_date: date = Query(...),
    end_date: date = Query(...),
    start_period: Optional[str] = Query(None),
    end_period: Optional[str] = Query(None),
    designer_id: Optional[int] = Query(None),
    exclude_task_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:write')),
):
    """前端实时冲突检查（不写库）"""
    from app.design.conflict_engine import check_conflict
    result = check_conflict(
        db, start_date, end_date,
        start_period=start_period or "am",
        end_period=end_period or "pm",
        designer_id=designer_id,
        exclude_task_id=exclude_task_id,
    )
    return {"code": 200, "message": "ok", "data": result}


# ── 排期模式 ──────────────────────────────────────────────


@router.get("/scheduling-mode")
def get_scheduling_mode(
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """获取当前排期模式"""
    return service.get_scheduling_mode_info(db)


@router.put("/scheduling-mode")
def update_scheduling_mode(
    data: ModeUpdate,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:manage')),
):
    """更新排期模式"""
    return service.update_scheduling_mode(db, data, data.operator_id, data.operator_name)


# ── 审计日志 ──────────────────────────────────────────────


@router.get("/audit-logs/{request_id}")
def get_audit_logs_by_request(
    request_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """查询指定申请单的操作日志"""
    items = db.query(DesignAuditLog).filter(
        DesignAuditLog.request_id == request_id,
    ).order_by(DesignAuditLog.created_at.asc()).all()

    return {
        "code": 200,
        "message": "ok",
        "data": [
            {
                "id": log.id,
                "request_id": log.request_id,
                "task_id": log.task_id,
                "operator_id": log.operator_id,
                "operator_name": log.operator_name,
                "operator_role": log.operator_role,
                "action": log.action,
                "from_status": log.from_status,
                "to_status": log.to_status,
                "comment": log.comment,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in items
        ],
    }


# ── 设计师管理 ────────────────────────────────────────────


@router.get("/designers")
def list_designers(
    is_active: Optional[bool] = Query(None),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """查询设计师列表"""
    query = db.query(DesignDesigner)
    if is_active is not None:
        query = query.filter(DesignDesigner.is_active == is_active)

    designers = query.all()
    return {
        "code": 200,
        "message": "ok",
        "data": [
            {
                "id": d.id,
                "name": d.name,
                "dingtalk_id": d.dingtalk_id,
                "email": d.email,
                "is_active": d.is_active,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in designers
        ],
    }


@router.post("/designers")
def create_designer(
    data: dict,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:manage')),
):
    """新建设计师"""
    designer = DesignDesigner(
        name=data["name"],
        dingtalk_id=data.get("dingtalk_id"),
        email=data.get("email"),
        is_active=data.get("is_active", True),
    )
    db.add(designer)
    db.commit()
    db.refresh(designer)
    return {
        "code": 200,
        "message": "ok",
        "data": {
            "id": designer.id,
            "name": designer.name,
            "dingtalk_id": designer.dingtalk_id,
            "email": designer.email,
            "is_active": designer.is_active,
        },
    }


@router.put("/designers/{designer_id}")
def update_designer(
    designer_id: int,
    data: dict,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:manage')),
):
    """编辑设计师"""
    designer = db.query(DesignDesigner).filter(DesignDesigner.id == designer_id).first()
    if not designer:
        return {"code": 404, "message": "设计师不存在", "data": None}

    for field in ("name", "dingtalk_id", "email", "is_active"):
        if field in data:
            setattr(designer, field, data[field])

    db.commit()
    db.refresh(designer)
    return {
        "code": 200,
        "message": "ok",
        "data": {
            "id": designer.id,
            "name": designer.name,
            "dingtalk_id": designer.dingtalk_id,
            "email": designer.email,
            "is_active": designer.is_active,
        },
    }


# ── 导出 Excel ────────────────────────────────────────────


@router.get("/export/tasks")
def export_tasks(
    start_date: date = Query(...),
    end_date: date = Query(...),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:audit', 'design:manage')),
):
    """导出设计任务为 Excel"""
    return service.export_tasks_excel(db, start_date, end_date)


# ── 统计报表 ──────────────────────────────────────────────


@router.get("/stats")
def get_stats(
    start_date: date = Query(...),
    end_date: date = Query(...),
    db: Session = Depends(get_db),
    # design_stats:read=设计统计页面码（063 拆分），保留 audit/manage 兼容
    _user: dict = Depends(require_any_permission('design_stats:read', 'design:audit', 'design:manage')),
):
    """获取设计模块统计"""
    return service.get_design_stats(db, start_date, end_date)


# ── 批量导入 ──────────────────────────────────────────────


@router.post("/import/requests")
async def import_requests(
    file: UploadFile = File(...),
    operator_id: int = Query(1),
    operator_name: str = Query("管理员"),
    operator_role: str = Query("salesperson"),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission('design:manage')),
):
    """批量导入预约申请"""
    contents = await file.read()
    operator_id, operator_name, _ = customer_media_service.user_identity(db, _user)
    operator_role = "design_staff"
    return service.batch_import_requests(
        db, contents, operator_id, operator_name, operator_role
    )


# ── 附件管理 ──────────────────────────────────────────────


def _can_upload_request_attachment(
    request: DesignScheduleRequest,
    user_id: int,
    payload: dict,
) -> bool:
    return (
        request.salesperson_id == user_id
        or "super_admin" in payload.get("roles", [])
        or "design:manage" in payload.get("permissions", [])
    )


@router.post("/requests/{request_id}/attachments")
async def upload_attachment(
    request_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:write', 'design:manage')),
):
    """上传附件到指定预约单"""
    operator_id, operator_name, _ = customer_media_service.user_identity(db, _user)
    req = db.query(DesignScheduleRequest).filter(
        DesignScheduleRequest.id == request_id,
        DesignScheduleRequest.deleted_at.is_(None),
    ).first()
    if not req:
        return {"code": 404, "message": "预约单不存在", "data": None}
    if not _can_upload_request_attachment(req, operator_id, _user):
        return {"code": 403, "message": "只能向本人预约上传附件", "data": None}

    # 检查附件数量限制
    existing_count = db.query(DesignRequestAttachment).filter(
        DesignRequestAttachment.request_id == request_id,
    ).count()
    if existing_count >= MAX_ATTACHMENTS_PER_REQUEST:
        return {"code": 400, "message": f"每个预约单最多上传 {MAX_ATTACHMENTS_PER_REQUEST} 个附件", "data": None}

    # 读取文件内容并检查大小
    contents = await file.read()
    if len(contents) > MAX_FILE_SIZE:
        return {"code": 400, "message": "单个文件不能超过 20MB", "data": None}

    # 生成唯一文件名，保留原始后缀
    ext = Path(file.filename).suffix if file.filename else ""
    stored_name = f"{request_id}_{uuid.uuid4().hex[:12]}{ext}"
    from app.design import attachment_storage
    from starlette.concurrency import run_in_threadpool
    await run_in_threadpool(attachment_storage.save, stored_name, contents, file.content_type, UPLOAD_DIR)

    attachment = DesignRequestAttachment(
        request_id=request_id,
        file_name=file.filename or "unnamed",
        file_path=str(stored_name),
        file_size=len(contents),
        content_type=file.content_type,
        uploaded_by=operator_id,
        uploaded_by_name=operator_name,
    )
    db.add(attachment)
    db.commit()
    db.refresh(attachment)

    return {
        "code": 200,
        "message": "上传成功",
        "data": {
            "id": attachment.id,
            "file_name": attachment.file_name,
            "file_size": attachment.file_size,
            "created_at": attachment.created_at.isoformat() if attachment.created_at else None,
        },
    }


@router.get("/requests/{request_id}/attachments")
def list_attachments(
    request_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """获取指定预约单的附件列表"""
    attachments = db.query(DesignRequestAttachment).filter(
        DesignRequestAttachment.request_id == request_id,
    ).order_by(DesignRequestAttachment.created_at.asc()).all()

    return {
        "code": 200,
        "message": "ok",
        "data": [
            {
                "id": a.id,
                "file_name": a.file_name,
                "file_size": a.file_size,
                "content_type": a.content_type,
                "uploaded_by_name": a.uploaded_by_name,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in attachments
        ],
    }


@router.get("/attachments/{attachment_id}/download")
def download_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:read', 'design:write', 'design:audit', 'design:manage',
                           'design_gantt:read', 'design_my:read', 'design_stats:read')),
):
    """下载附件"""
    attachment = db.query(DesignRequestAttachment).filter(
        DesignRequestAttachment.id == attachment_id,
    ).first()
    if not attachment:
        return {"code": 404, "message": "附件不存在", "data": None}

    from app.design import attachment_storage
    file_path = attachment_storage.read(attachment.file_path, UPLOAD_DIR)
    if not file_path.is_file():
        return {"code": 404, "message": "文件不存在", "data": None}

    return FileResponse(
        path=file_path,
        filename=attachment.file_name,
        media_type=attachment.content_type or "application/octet-stream",
    )


@router.delete("/attachments/{attachment_id}")
def delete_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission('design:write', 'design:manage')),
):
    """删除附件"""
    operator_id, _, _ = customer_media_service.user_identity(db, _user)
    attachment = db.query(DesignRequestAttachment).filter(
        DesignRequestAttachment.id == attachment_id,
    ).first()
    if not attachment:
        return {"code": 404, "message": "附件不存在", "data": None}
    request = db.query(DesignScheduleRequest).filter(
        DesignScheduleRequest.id == attachment.request_id,
        DesignScheduleRequest.deleted_at.is_(None),
    ).first()
    if not request:
        return {"code": 404, "message": "预约单不存在", "data": None}
    if not _can_upload_request_attachment(request, operator_id, _user):
        return {"code": 403, "message": "只能删除本人预约的附件", "data": None}

    from app.design import attachment_storage
    key = attachment.file_path
    db.delete(attachment)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    attachment_storage.cleanup_unreferenced(db, key, UPLOAD_DIR)

    return {"code": 200, "message": "删除成功", "data": None}
