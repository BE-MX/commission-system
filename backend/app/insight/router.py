"""方舟洞见 — API 路由"""

from __future__ import annotations

import logging
from datetime import date, datetime
from app.core.time import beijing_today
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
)
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.auth.dependencies import get_current_user
from app.core.response import ok as _ok
from app.insight import service
from app.insight.schemas import (
    CaseManualCreate,
    CasePublish,
    CaseUpdate,
    MinutesUpload,
    ReportImport,
    SourceCreate,
    SourceUpdate,
    SourceCreateV2,
    TaskUpdate,
    InsightItemCreate,
    InsightItemUpdate,
    IntelligenceReportGenerate,
    ScheduleRuleCreate,
    ScheduleRuleUpdate,
)

logger = logging.getLogger("insight")
from app.insight.dependencies import (
    _has_perm,
    _has_any_perm,
    _require_insight_view,
    _require_insight_admin,
    _require_case_view,
    _require_minutes_view,
    _require_minutes_write,
    _require_opportunity_read,
    _require_opportunity_write,
    _require_opportunity_manage,
    _require_radar_read,
    _require_radar_write,
    _require_radar_manage,
    _verify_import_api_key,
    _serialize_source,
)

router = APIRouter()

INTERNAL_REPORT_TYPES = {"shop_analysis", "competitor_analysis", "inquiry_analysis"}


# ──────────────────────────────────────────────────────
# 报告(Reports)
# ──────────────────────────────────────────────────────

# ── 情报速览报告（固定路径放前面，避免被 /reports/{report_id} 吞掉）──
@router.get("/reports/intelligence")
def list_intelligence(
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_view),
):
    from app.insight.intelligence_service import list_intelligence_reports
    result = list_intelligence_reports(db, status=status, page=page, page_size=page_size)
    return _ok(result)


@router.post("/reports/intelligence/generate")
def generate_intelligence(
    data: IntelligenceReportGenerate,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    """手动触发生成行业情报速览报告。"""
    from app.insight.intelligence_service import generate_intelligence_report
    try:
        user_id = int(user.get("sub")) if user.get("sub") else None
        report = generate_intelligence_report(db, data, user_id=user_id)
        return _ok({
            "id": report.id,
            "status": report.status,
            "title": report.title,
        }, "报告生成中")
    except Exception as e:
        logger.exception("生成情报速览失败")
        raise HTTPException(status_code=500, detail=f"生成失败: {str(e)[:200]}")


@router.get("/reports/intelligence/{report_id}/html")
def get_intelligence_html(
    report_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_view),
):
    from app.insight.intelligence_service import get_intelligence_report_html
    try:
        html = get_intelligence_report_html(db, report_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return Response(content=html, media_type="text/html; charset=utf-8")


@router.delete("/reports/intelligence/{report_id}")
def delete_intelligence(
    report_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    from app.insight.intelligence_service import delete_intelligence_report
    try:
        delete_intelligence_report(db, report_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return _ok(None, "已删除")


@router.patch("/reports/intelligence/{report_id}/pin")
def pin_intelligence(
    report_id: int,
    is_pinned: bool = Query(True),
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    from app.insight.intelligence_service import pin_report
    report = pin_report(db, report_id, is_pinned)
    return _ok({"id": report.id, "is_pinned": bool(report.is_pinned)}, "已更新")


# ── 通用报告 ─────────────────────────────────────────
@router.get("/reports")
def list_reports(
    report_type: Optional[str] = Query(None, description="支持逗号分隔多个类型"),
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_view),
):
    # 内部类型权限校验
    can_internal = _has_any_perm(user, ["insight:internal_read", "insight:admin"])
    if report_type:
        types = {t.strip() for t in report_type.split(",") if t.strip()}
        internal = types & INTERNAL_REPORT_TYPES
        if internal and not can_internal:
            raise HTTPException(status_code=403, detail="无权查看内部经营报告")
    result = service.list_reports(
        db,
        report_type=report_type,
        start_date=start_date,
        end_date=end_date,
        status=status,
        page=page,
        page_size=page_size,
        # 无 internal 权限的裸查询（不带 type）不得枚举内部报告标题/元数据
        exclude_types=None if (report_type or can_internal) else INTERNAL_REPORT_TYPES,
    )
    return _ok(result)


@router.get("/reports/{report_id}")
def get_report(
    report_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_view),
):
    r = service.get_report(db, report_id)
    if r.report_type in INTERNAL_REPORT_TYPES and not _has_any_perm(user, ["insight:internal_read", "insight:admin"]):
        raise HTTPException(status_code=403, detail="无权查看内部经营报告")
    return _ok({
        "id": r.id,
        "report_type": r.report_type,
        "report_date": r.report_date.isoformat() if r.report_date else None,
        "title": r.title,
        "status": r.status,
        "report_metadata": r.report_metadata,
        "error_msg": r.error_msg,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "source_data": r.source_data,
    })


@router.get("/reports/{report_id}/html")
def get_report_html(
    report_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_view),
):
    r = service.get_report(db, report_id)
    if r.report_type in INTERNAL_REPORT_TYPES and not _has_any_perm(user, ["insight:internal_read", "insight:admin"]):
        raise HTTPException(status_code=403, detail="无权查看内部经营报告")
    try:
        html = service.get_report_html(db, report_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return Response(content=html, media_type="text/html; charset=utf-8")


@router.post("/reports/{report_id}/regenerate")
def regenerate_report(
    report_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    r = service.get_report(db, report_id)
    try:
        if r.report_type == "industry_daily":
            report = service.generate_industry_daily_report(db, report_date=r.report_date)
        elif r.report_type == "ai_tools":
            report = service.generate_ai_tools_report(db, report_date=r.report_date)
        else:
            raise HTTPException(status_code=400, detail=f"暂不支持重新生成 {r.report_type} 类型")
        return _ok({"id": report.id, "status": report.status}, "已重新生成")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Regenerate report failed: id=%s", report_id)
        raise HTTPException(status_code=500, detail=f"生成失败: {str(e)[:200]}")


@router.post("/reports/generate/{report_type}")
def trigger_report_generation(
    report_type: str,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    """手动触发报告生成（管理员用）。"""
    if report_type not in ("industry_daily", "ai_tools"):
        raise HTTPException(status_code=400, detail="report_type 仅支持 industry_daily 或 ai_tools")
    try:
        if report_type == "industry_daily":
            report = service.generate_industry_daily_report(db, report_date=beijing_today())
        else:
            report = service.generate_ai_tools_report(db, report_date=beijing_today())
        return _ok(
            {"id": report.id, "report_type": report.report_type, "status": report.status},
            "报告生成成功",
        )
    except Exception as e:
        logger.exception("手动生成报告失败: %s", report_type)
        raise HTTPException(status_code=500, detail=f"生成失败: {str(e)[:200]}")


@router.post("/reports/import")
def import_report(
    data: ReportImport,
    db: Session = Depends(get_db),
    _: bool = Depends(_verify_import_api_key),
):
    r = service.import_report(db, data)
    return _ok({"id": r.id, "status": r.status, "report_date": r.report_date.isoformat()}, "导入成功")


# ──────────────────────────────────────────────────────
# 信源(Sources)
# ──────────────────────────────────────────────────────

@router.get("/sources")
def list_sources(
    source_type: Optional[str] = None,
    is_active: Optional[bool] = None,
    pipeline: Optional[str] = None,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    rows = service.list_sources(db, source_type=source_type, is_active=is_active, pipeline=pipeline)
    return _ok([_serialize_source(s) for s in rows])


@router.get("/sources/{source_id}")
def get_source(
    source_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    s = service.get_source(db, source_id)
    return _ok(_serialize_source(s))


@router.post("/sources")
def create_source(
    data: SourceCreate,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    s = service.create_source(db, data)
    return _ok(_serialize_source(s), "创建成功")


@router.put("/sources/{source_id}")
def update_source(
    source_id: int,
    data: SourceUpdate,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    s = service.update_source(db, source_id, data)
    return _ok(_serialize_source(s), "更新成功")


@router.delete("/sources/{source_id}")
def delete_source(
    source_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    service.delete_source(db, source_id)
    return _ok(None, "已禁用")


@router.post("/sources/{source_id}/test")
def test_source(
    source_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    result = service.test_source(db, source_id)
    return _ok(result)


@router.post("/sources/{source_id}/collect")
def trigger_source_collection(
    source_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    """对指定信源立即触发一次采集。"""
    from app.insight.collector_service import collect_source
    result = collect_source(db, source_id)
    return _ok(result)


# ──────────────────────────────────────────────────────
# 定时规则(Schedule Rules)
# ──────────────────────────────────────────────────────

@router.get("/schedule-rules")
def list_schedule_rules(
    is_active: Optional[bool] = None,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    from app.insight.schedule_service import list_rules
    rows = list_rules(db, is_active=is_active)
    return _ok([{
        "id": r.id,
        "rule_name": r.rule_name,
        "is_active": bool(r.is_active),
        "cron_expression": r.cron_expression,
        "config_json": r.config_json,
        "notify_dingtalk": bool(r.notify_dingtalk),
        "last_run_at": r.last_run_at.isoformat() if r.last_run_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows])


@router.post("/schedule-rules")
def create_schedule_rule(
    data: ScheduleRuleCreate,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    from app.insight.schedule_service import create_rule
    r = create_rule(db, data)
    return _ok({
        "id": r.id,
        "rule_name": r.rule_name,
        "is_active": bool(r.is_active),
        "cron_expression": r.cron_expression,
    }, "创建成功")


@router.put("/schedule-rules/{rule_id}")
def update_schedule_rule(
    rule_id: int,
    data: ScheduleRuleUpdate,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    from app.insight.schedule_service import update_rule
    r = update_rule(db, rule_id, data)
    return _ok({
        "id": r.id,
        "rule_name": r.rule_name,
        "is_active": bool(r.is_active),
    }, "更新成功")


@router.patch("/schedule-rules/{rule_id}/toggle")
def toggle_schedule_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    from app.insight.schedule_service import toggle_rule
    r = toggle_rule(db, rule_id)
    return _ok({"id": r.id, "is_active": bool(r.is_active)}, "已切换")


# ──────────────────────────────────────────────────────
# 情报条目(Items)
# ──────────────────────────────────────────────────────

@router.get("/items")
def list_items(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    source_ids: Optional[str] = Query(None, description="逗号分隔信源ID"),
    source_types: Optional[str] = Query(None, description="逗号分隔信源类型"),
    item_types: Optional[str] = Query(None, description="逗号分隔条目类型"),
    credibility_labels: Optional[str] = Query(None, description="逗号分隔可信度标签"),
    tags: Optional[str] = Query(None, description="逗号分隔标签"),
    is_featured: Optional[bool] = None,
    status: Optional[str] = Query(None, description="active/archived/flagged"),
    keyword: Optional[str] = None,
    sort_by: str = Query("collected_at"),
    sort_desc: bool = Query(True),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_view),
):
    from app.insight.item_service import list_items as _list_items
    result = _list_items(
        db,
        start_date=start_date,
        end_date=end_date,
        source_ids=[int(x) for x in source_ids.split(",") if x.strip()] if source_ids else None,
        source_types=[x.strip() for x in source_types.split(",") if x.strip()] if source_types else None,
        item_types=[x.strip() for x in item_types.split(",") if x.strip()] if item_types else None,
        credibility_labels=[x.strip() for x in credibility_labels.split(",") if x.strip()] if credibility_labels else None,
        tags=[x.strip() for x in tags.split(",") if x.strip()] if tags else None,
        is_featured=is_featured,
        status=status,
        keyword=keyword,
        sort_by=sort_by,
        sort_desc=sort_desc,
        page=page,
        page_size=page_size,
    )
    # SQLAlchemy ORM 对象不能直接 JSON 序列化，需要手动转 dict
    items = [_serialize_item(item) for item in result["items"]]
    return _ok({"total": result["total"], "items": items, "page": result["page"], "page_size": result["page_size"]})


@router.get("/items/{item_id}")
def get_item(
    item_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_view),
):
    from app.insight.item_service import get_item as _get_item
    item = _get_item(db, item_id)
    return _ok(_serialize_item_detail(item))


@router.patch("/items/{item_id}/feature")
def toggle_item_feature(
    item_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    from app.insight.item_service import toggle_feature
    item = toggle_feature(db, item_id)
    return _ok(_serialize_item(item), "已更新")


@router.patch("/items/{item_id}/status")
def update_item_status(
    item_id: int,
    status: str = Query(..., description="active/archived/flagged"),
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    from app.insight.item_service import update_status
    item = update_status(db, item_id, status)
    return _ok(_serialize_item(item), "已更新")


@router.post("/items/upload")
async def upload_md(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    tags: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    """手工上传 MD 文件入库。"""
    from app.insight.item_service import upload_manual_md
    if not file.filename or not file.filename.endswith(".md"):
        raise HTTPException(status_code=400, detail="仅支持 .md 文件")
    content = (await file.read()).decode("utf-8", errors="replace")
    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
    item = upload_manual_md(db, title=title or file.filename, content_md=content, tags=tag_list)
    return _ok(_serialize_item(item), "上传成功")


@router.post("/items/batch/feature")
def batch_feature(
    item_ids: list[int],
    is_featured: bool = True,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    from app.insight.item_service import batch_toggle_feature
    count = batch_toggle_feature(db, item_ids, is_featured)
    return _ok({"count": count}, "批量更新成功")


@router.post("/items/batch/status")
def batch_status(
    item_ids: list[int],
    status: str = Query(...),
    db: Session = Depends(get_db),
    user: dict = Depends(_require_insight_admin),
):
    from app.insight.item_service import batch_update_status
    count = batch_update_status(db, item_ids, status)
    return _ok({"count": count}, "批量更新成功")


# ──────────────────────────────────────────────────────
# 案例库(Cases)
# ──────────────────────────────────────────────────────

@router.post("/cases/upload")
async def upload_case(
    source_type: str = Form(...),
    text: Optional[str] = Form(None),
    share_person: Optional[str] = Form(None),
    share_date: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    if not _has_any_perm(user, ["insight_case:write", "insight:admin"]):
        raise HTTPException(status_code=403, detail="权限不足:需要 insight_case:write")

    user_id = int(user.get("sub"))
    user_name = user.get("username", "")

    file_path = None
    if source_type == "screenshot":
        if not file:
            raise HTTPException(status_code=400, detail="screenshot 模式需要上传文件")
        from app.insight.file_service import save
        try:
            file_path = save(file.file, file.filename or 'upload.png')
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
    elif source_type == "text_paste":
        if not text or not text.strip():
            raise HTTPException(status_code=400, detail="text_paste 模式需要传入 text")
    else:
        raise HTTPException(status_code=400, detail="非法的 source_type")

    sd = None
    if share_date:
        try:
            sd = date.fromisoformat(share_date)
        except ValueError:
            raise HTTPException(status_code=400, detail="share_date 格式应为 YYYY-MM-DD")

    case = service.upload_case(
        db,
        user_id=user_id,
        user_name=user_name,
        source_type=source_type,
        text=text,
        file_path=file_path,
        share_person=share_person,
        share_date=sd,
    )
    return _ok({"case_id": case.id, "status": case.status, "error_msg": case.error_msg}, "上传成功")


@router.post("/cases/manual")
def manual_create_case(
    data: CaseManualCreate,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    if not _has_any_perm(user, ["insight_case:write", "insight:admin"]):
        raise HTTPException(status_code=403, detail="权限不足:需要 insight_case:write")
    user_id = int(user.get("sub"))
    case = service.manual_create_case(db, user_id=user_id, user_name=user.get("username", ""), data=data)
    return _ok(_serialize_case(case, user_id), "发布成功")


@router.get("/cases/{case_id}/status")
def get_case_status(
    case_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_case_view),
):
    return _ok(service.get_case_status(db, case_id))


@router.post("/cases/{case_id}/publish")
def publish_case(
    case_id: int,
    data: CasePublish,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    if not _has_any_perm(user, ["insight_case:write", "insight:admin"]):
        raise HTTPException(status_code=403, detail="权限不足:需要 insight_case:write")
    user_id = int(user.get("sub"))
    case = service.publish_case(db, case_id, user_id, data)
    return _ok(_serialize_case(case, user_id), "已发布")


@router.put("/cases/{case_id}")
def update_case(
    case_id: int,
    data: CaseUpdate,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    if not _has_any_perm(user, ["insight_case:write", "insight:admin"]):
        raise HTTPException(status_code=403, detail="权限不足:需要 insight_case:write")
    user_id = int(user.get("sub"))
    is_admin = _has_perm(user, "insight:admin")
    case = service.update_case(db, case_id, user_id, is_admin, data)
    return _ok(_serialize_case(case, user_id), "已更新")


@router.get("/cases")
def list_cases(
    share_person: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    product_type: Optional[str] = None,
    market: Optional[str] = None,
    tag: Optional[str] = None,
    q: Optional[str] = None,
    sort: str = Query("date", pattern="^(date|likes)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    user: dict = Depends(_require_case_view),
):
    user_id = int(user.get("sub")) if user.get("sub") else None
    result = service.list_cases(
        db,
        share_person=share_person,
        start_date=start_date,
        end_date=end_date,
        product_type=product_type,
        market=market,
        tag=tag,
        q=q,
        page=page,
        page_size=page_size,
        sort=sort,
    )
    items = [_serialize_case(c, user_id) for c in result["items"]]
    return _ok({"total": result["total"], "items": items})


@router.get("/cases/{case_id}")
def get_case_detail(
    case_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_case_view),
):
    user_id = int(user.get("sub")) if user.get("sub") else None
    case = service.get_case_detail(db, case_id, user_id)
    return _ok(_serialize_case(case, user_id))


@router.get('/cases/{case_id}/image')
# require_permission exemption: uses the same explicit case-view dependency as detail.
def case_image(case_id: int, db: Session = Depends(get_db), user: dict = Depends(_require_case_view)):
    from app.insight.file_service import response
    return response(db, case_id)


@router.delete("/cases/{case_id}")
def delete_case(
    case_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    if not _has_any_perm(user, ["insight_case:write", "insight:admin"]):
        raise HTTPException(status_code=403, detail="权限不足:需要 insight_case:write")
    user_id = int(user.get("sub"))
    is_admin = _has_perm(user, "insight:admin")
    service.delete_case(db, case_id, user_id, is_admin=is_admin)
    return _ok(None, "已删除")


@router.post("/cases/{case_id}/like")
def toggle_like(
    case_id: int,
    delta: int = Query(1),
    db: Session = Depends(get_db),
    # 点赞是查看者的个人反应，凡可见案例库者均可点，有意不设 write 档
    user: dict = Depends(_require_case_view),
):
    if delta not in (1, -1):
        raise HTTPException(status_code=400, detail="delta 必须为 1 或 -1")
    new_count = service.toggle_case_like(db, case_id, delta)
    return _ok({"case_id": case_id, "like_count": new_count})


def _serialize_case(c, current_user_id: Optional[int] = None):
    return {
        "id": c.id,
        "title": c.title,
        "scenario": c.scenario,
        "what_was_done": c.what_was_done,
        "result": c.result,
        "customer_name": c.customer_name,
        "tags": c.tags or [],
        "attachments": c.attachments or [],
        "highlights": c.highlights,
        "customer_type": c.customer_type,
        "market": c.market,
        "product_type": c.product_type,
        "key_phrases": c.key_phrases,
        "raw_summary": c.raw_summary,
        "original_content": c.original_content,
        "source_type": c.source_type,
        "image_path": c.image_path,
        "share_person": c.share_person,
        "share_date": c.share_date.isoformat() if c.share_date else None,
        "uploaded_by": c.uploaded_by,
        "status": c.status,
        "error_msg": c.error_msg,
        "like_count": c.like_count or 0,
        "view_count": c.view_count or 0,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        "is_owner": current_user_id is not None and current_user_id == c.uploaded_by,
        # SKILL-based 扩展字段
        "customer_country": c.customer_country,
        "communication_channel": c.communication_channel,
        "communication_period": c.communication_period,
        "total_rounds": c.total_rounds,
        "final_result": c.final_result,
        "background_check_status": c.background_check_status,
        "rounds_analysis": c.rounds_analysis,
        "dimension_scores": c.dimension_scores,
        "golden_phrases": c.golden_phrases,
        "red_flags": c.red_flags,
        "core_strengths": c.core_strengths,
        "result_analysis": c.result_analysis,
        "improvements": c.improvements,
        "next_actions": c.next_actions,
        "ai_draft": c.ai_draft,
        "user_corrections": c.user_corrections,
    }


# ──────────────────────────────────────────────────────
# 周会纪要(Minutes)
# ──────────────────────────────────────────────────────

@router.post("/minutes/upload")
def upload_minutes(
    data: MinutesUpload,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    if not _has_any_perm(user, ["insight_minutes:write", "insight:admin"]):
        raise HTTPException(status_code=403, detail="权限不足:需要 insight_minutes:write")
    user_id = int(user.get("sub"))
    m = service.upload_minutes(db, user_id, data)
    return _ok({"id": m.id, "status": m.status, "error_msg": m.error_msg}, "上传成功")


@router.get("/minutes/{minutes_id}/status")
def get_minutes_status(
    minutes_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_minutes_view),
):
    return _ok(service.get_minutes_status(db, minutes_id))


@router.get("/minutes")
def list_minutes(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    user: dict = Depends(_require_minutes_view),
):
    return _ok(service.list_minutes(db, start_date=start_date, end_date=end_date, page=page, page_size=page_size))


@router.get("/minutes/{minutes_id}")
def get_minutes_detail(
    minutes_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_minutes_view),
):
    return _ok(service.get_minutes_detail(db, minutes_id))


@router.post("/minutes/{minutes_id}/knowledge-update-items")
def generate_minutes_knowledge_updates(
    minutes_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_minutes_view),
):
    from app.knowledge import update_item_service
    from app.knowledge.service import KnowledgeError

    try:
        result = update_item_service.generate_from_minutes(db, user, minutes_id)
    except KnowledgeError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    except Exception as exc:
        logger.warning("Generate minutes knowledge updates failed: %s", type(exc).__name__)
        print(f"[insight.minutes] knowledge update generation failed: {type(exc).__name__}", flush=True)
        raise HTTPException(502, "知识待更新生成失败，请重试") from exc
    return _ok(result, "知识待更新已生成" if result["created"] else "该纪要已生成过知识待更新")


@router.patch("/tasks/{task_id}")
def update_task(
    task_id: int,
    data: TaskUpdate,
    db: Session = Depends(get_db),
    # 改任务状态是写操作，read 档不可写（2026-07-12 修正读写错位）
    user: dict = Depends(_require_minutes_write),
):
    user_id = int(user.get("sub"))
    t = service.update_task(db, task_id, user_id, data)
    return _ok({
        "id": t.id,
        "minutes_id": t.minutes_id,
        "status": t.status,
        "completed_at": t.completed_at.isoformat() if t.completed_at else None,
        "completed_by": t.completed_by,
        "notes": t.notes,
    })


@router.get("/minutes/{minutes_id}/tasks/export")
def export_tasks(
    minutes_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(_require_minutes_view),
):
    filename, csv_text = service.export_tasks_csv(db, minutes_id)
    # 加 BOM 让 Excel 直接识别 UTF-8
    body = "﻿" + csv_text
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ──────────────────────────────────────────────────────
# 工作台首页摘要
# ──────────────────────────────────────────────────────

@router.get("/dashboard/summary")
def dashboard_summary(
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    user_name = user.get("username", "")
    return _ok(service.get_dashboard_summary(db, user_name=user_name))


# ── 序列化辅助 ──────────────────────────────────────────

def _serialize_item(item) -> dict:
    return {
        "id": item.id,
        "source_id": item.source_id,
        "source_type": item.source_type,
        "collected_at": item.collected_at.isoformat() if item.collected_at else None,
        "published_at": item.published_at.isoformat() if item.published_at else None,
        "original_url": item.original_url,
        "title": item.title,
        "content_mode": item.content_mode,
        "content_md": item.content_md,
        "credibility_score": item.credibility_score,
        "credibility_label": item.credibility_label,
        "tags": item.tags or [],
        "item_type": item.item_type,
        "related_competitor": item.related_competitor,
        "is_featured": bool(item.is_featured),
        "status": item.status,
        "like_count": item.like_count,
        "comment_count": item.comment_count,
        "media_type": item.media_type,
        "ai_signal": item.ai_signal,
        "priority": item.priority,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


def _serialize_item_detail(item) -> dict:
    base = _serialize_item(item)
    base.update({
        "credibility_note": item.credibility_note,
        "ai_meaning": item.ai_meaning,
        "ai_action_hint": item.ai_action_hint,
    })
    return base


# ──────────────────────────────────────────────────────
# ── 客户机会台 ───────────────────────────────────────
# ──────────────────────────────────────────────────────

def list_my_opportunities(
    status: str = Query(None),
    priority_level: str = Query(None),
    source: str = Query(None),
    keyword: str = Query(None),
    date_from: str = Query(None),
    date_to: str = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _user: dict = Depends(_require_opportunity_read),
):
    from app.insight.customer_opportunity_service import list_my_opportunities as _list
    user_id = _user["sub"]
    result = _list(db, user_id, status, priority_level, source, keyword, date_from, date_to, page, page_size)
    return _ok({
        "items": [_serialize_opportunity(o) for o in result["items"]],
        "total": result["total"],
        "page": result["page"],
        "page_size": result["page_size"],
    })


def get_my_stats(
    db: Session = Depends(get_db),
    _user: dict = Depends(_require_opportunity_read),
):
    from app.insight.customer_opportunity_service import get_opportunity_stats
    user_id = _user["sub"]
    return _ok(get_opportunity_stats(db, user_id))


def get_opportunity_detail(
    opp_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(_require_opportunity_read),
):
    from app.insight.customer_opportunity_service import get_opportunity
    from app.customer.access_service import CustomerAccessDenied, require_customer_access
    opp = get_opportunity(db, opp_id)
    if not opp:
        raise HTTPException(status_code=404, detail="机会不存在或无权访问")
    try:
        require_customer_access(
            db,
            customer_id=opp.customer_id,
            user=_user,
            action_permissions={
                "customer_opportunity:read",
                "customer_opportunity:write",
                "customer_opportunity:manage",
            },
            manage_permissions={"customer_opportunity:manage"},
        )
    except CustomerAccessDenied as exc:
        raise HTTPException(
            status_code=404,
            detail="机会不存在或无权访问",
        ) from exc
    return _ok(_serialize_opportunity_detail(opp))


def update_opp_status(
    opp_id: int,
    status: str = Query(..., description="新状态"),
    note: str = Query(None),
    close_reason_code: str = Query(None),
    close_reason_text: str = Query(None, max_length=1000),
    evidence_event_ids: list[int] = Query(default=[]),
    evidence_fact_ids: list[int] = Query(default=[]),
    linked_order_id: int = Query(None),
    db: Session = Depends(get_db),
    _user: dict = Depends(_require_opportunity_write),
):
    from app.insight.customer_opportunity_service import update_opportunity_status
    from app.customer.workflow_service import CustomerWorkflowNotFound
    try:
        opp = update_opportunity_status(
            db,
            opp_id,
            status,
            note,
            _user["sub"],
            evidence_event_ids=tuple(evidence_event_ids),
            evidence_fact_ids=tuple(evidence_fact_ids),
            linked_order_id=linked_order_id,
            close_reason_code=close_reason_code,
            close_reason_text=close_reason_text,
            can_manage=_has_perm(_user, "customer_opportunity:manage"),
        )
        return _ok({"id": opp.id, "status": opp.status}, message="状态已更新")
    except ValueError as e:
        if isinstance(e, CustomerWorkflowNotFound) or str(e) == "OPPORTUNITY_ACTOR_FORBIDDEN":
            raise HTTPException(
                status_code=404,
                detail="机会不存在或无权访问",
            ) from e
        if str(e) == "MANUAL_WON_PERMISSION_REQUIRED":
            raise HTTPException(
                status_code=403,
                detail="缺少无订单人工确认成交权限",
            ) from e
        raise HTTPException(status_code=409, detail=str(e))


def admin_list_all(
    status: str = Query(None),
    priority_level: str = Query(None),
    owner_user_id: int = Query(None),
    resolve_status: str = Query(None),
    keyword: str = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _user: dict = Depends(_require_opportunity_manage),
):
    from app.insight.customer_opportunity_service import list_all_opportunities as _list
    result = _list(db, status, priority_level, owner_user_id, resolve_status, keyword, page, page_size)
    return _ok({
        "items": [_serialize_opportunity(o) for o in result["items"]],
        "total": result["total"],
        "page": result["page"],
        "page_size": result["page_size"],
    })


def admin_list_unassigned(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _user: dict = Depends(_require_opportunity_manage),
):
    from app.insight.customer_opportunity_service import list_unassigned_opportunities as _list
    result = _list(db, page, page_size)
    return _ok({
        "items": [_serialize_opportunity(o) for o in result["items"]],
        "total": result["total"],
        "page": result["page"],
        "page_size": result["page_size"],
    })


def admin_assign(
    opp_id: int,
    user_id: int = Query(..., description="方舟用户ID"),
    db: Session = Depends(get_db),
    _user: dict = Depends(_require_opportunity_manage),
):
    from app.insight.customer_opportunity_service import assign_opportunity
    try:
        opp = assign_opportunity(db, opp_id, user_id, _user["sub"])
        return _ok({"id": opp.id, "owner_user_id": opp.owner_user_id}, message="已分配")
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ── 机会序列化 ──────────────────────────────────────────

def _serialize_opportunity(o) -> dict:
    return {
        "id": o.id,
        "customer_id": o.customer_id,
        "opportunity_type": o.opportunity_type,
        "source": o.source,
        "source_system": o.source_system,
        "source_account_key": o.source_account_key,
        "source_key": o.source_key,
        "owner_user_id": o.owner_user_id,
        "priority_level": o.priority_level,
        "confidence_score": o.confidence_score,
        "urgency": o.urgency,
        "title": o.title,
        "summary": o.summary,
        "status": o.status,
        "next_step": o.next_step,
        "next_step_due_at": o.next_step_due_at.isoformat() if o.next_step_due_at else None,
        "due_at": o.due_at.isoformat() if o.due_at else None,
        "latest_message_at": o.latest_message_at.isoformat() if o.latest_message_at else None,
        "handled_at": o.handled_at.isoformat() if o.handled_at else None,
        "created_at": o.created_at.isoformat() if o.created_at else None,
        "updated_at": o.updated_at.isoformat() if o.updated_at else None,
    }


def _serialize_opportunity_detail(o) -> dict:
    base = _serialize_opportunity(o)
    base.update({
        "source_ref_type": o.source_ref_type,
        "source_ref_id": o.source_ref_id,
        "primary_contact_id": o.primary_contact_id,
        "expected_amount": str(o.expected_amount) if o.expected_amount is not None else None,
        "currency": o.currency,
        "expected_close_date": o.expected_close_date.isoformat() if o.expected_close_date else None,
        "stage_probability": o.stage_probability,
        "forecast_category": o.forecast_category,
        "product_requirement_json": o.product_requirement_json,
        "competitor_json": o.competitor_json,
        "recommended_strategy": o.recommended_strategy,
        "opening_message_en": o.opening_message_en,
        "follow_up_message_en": o.follow_up_message_en,
        "evidence_fact_ids": o.evidence_fact_ids,
        "linked_order_id": o.linked_order_id,
        "close_reason_code": o.close_reason_code,
        "close_reason_text": o.close_reason_text,
    })
    return base


# ── 客户经营雷达 ──────────────────────────────────────────


def _get_user_id(user: dict) -> int:
    return user["sub"]


def _run_radar_action_mutation(operation):
    from app.customer.workflow_service import CustomerWorkflowNotFound

    try:
        return operation()
    except ValueError as exc:
        if isinstance(exc, CustomerWorkflowNotFound) or str(exc) in {
            "ACTION_OWNER_REQUIRED",
            "ACTION_ACTOR_FORBIDDEN",
        }:
            raise HTTPException(
                status_code=404,
                detail="行动不存在或无权访问",
            ) from exc
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _customer_radar_access(db: Session, customer_id: int, user: dict):
    from app.customer.access_service import (
        CustomerAccessDenied,
        require_customer_access,
    )

    try:
        return require_customer_access(
            db,
            customer_id=customer_id,
            user=user,
            action_permissions={
                "customer_radar:read",
                "customer_radar:write",
                "customer_radar:manage",
            },
            manage_permissions={"customer_radar:manage"},
        )
    except CustomerAccessDenied as exc:
        raise HTTPException(status_code=403, detail="无权访问该客户") from exc


def _require_customer_radar_scope(
    db: Session,
    customer_id: int,
    user: dict,
) -> None:
    _customer_radar_access(db, customer_id, user)


def radar_daily_focus(
    action_date: Optional[str] = Query(None, description="日期 YYYY-MM-DD"),
    thread_group: Optional[str] = Query(None, description="经营线索分组"),
    _user: dict = Depends(_require_radar_read),
    db: Session = Depends(get_db),
):
    """今日经营重点（按经营线索分组）"""
    from app.insight.customer_radar_service import get_daily_focus
    uid = _get_user_id(_user)
    d = date.fromisoformat(action_date) if action_date else None
    return _ok(get_daily_focus(db, uid, d, thread_group))


def radar_thread_counts(
    action_date: Optional[str] = Query(None, description="日期 YYYY-MM-DD"),
    _user: dict = Depends(_require_radar_read),
    db: Session = Depends(get_db),
):
    """各线索数量"""
    from app.insight.customer_radar_service import get_thread_counts
    uid = _get_user_id(_user)
    d = date.fromisoformat(action_date) if action_date else None
    return _ok(get_thread_counts(db, uid, d))


def radar_actions(
    action_date: Optional[str] = Query(None, description="日期 YYYY-MM-DD"),
    thread_group: Optional[str] = Query(None, description="经营线索分组"),
    action_status: Optional[str] = Query(None, description="行动状态"),
    _user: dict = Depends(_require_radar_read),
    db: Session = Depends(get_db),
):
    """平铺行动列表"""
    from app.insight.customer_radar_service import get_daily_focus
    uid = _get_user_id(_user)
    d = date.fromisoformat(action_date) if action_date else None
    focus = get_daily_focus(db, uid, d, thread_group)
    # 展平
    all_actions = []
    for thread in focus.get("threads", []):
        for action in thread.get("actions", []):
            if action_status and action.get("action_status") != action_status:
                continue
            action["thread_label"] = thread["label"]
            action["thread_color"] = thread["color"]
            all_actions.append(action)
    return _ok({"actions": all_actions, "total": len(all_actions)})


def radar_complete_action(
    action_id: int,
    feedback: Optional[str] = Query(None),
    note: Optional[str] = Query(None),
    outcome_code: str = Query("other"),
    channel: Optional[str] = Query(None),
    occurred_at: Optional[str] = Query(None),
    summary: Optional[str] = Query(None, max_length=1000),
    next_step: Optional[str] = Query(None, max_length=1000),
    _user: dict = Depends(_require_radar_write),
    db: Session = Depends(get_db),
):
    """完成行动"""
    from app.insight.customer_radar_service import complete_action, _serialize_action
    uid = _get_user_id(_user)
    occurred = datetime.fromisoformat(occurred_at) if occurred_at else None
    action = _run_radar_action_mutation(
        lambda: complete_action(
            db,
            action_id,
            uid,
            feedback,
            note,
            outcome_code=outcome_code,
            channel=channel,
            occurred_at=occurred,
            summary=summary,
            next_step=next_step,
        )
    )
    data = _serialize_action(action)
    data["activity_event_id"] = (
        ((action.feedback_json or {}).get("completion") or {}).get(
            "activity_event_id"
        )
    )
    return _ok(data)


def radar_dismiss_action(
    action_id: int,
    reason_code: str = Query("user_dismissed"),
    note: Optional[str] = Query(None),
    _user: dict = Depends(_require_radar_write),
    db: Session = Depends(get_db),
):
    """忽略行动"""
    from app.insight.customer_radar_service import dismiss_action, _serialize_action
    uid = _get_user_id(_user)
    action = _run_radar_action_mutation(
        lambda: dismiss_action(
            db,
            action_id,
            uid,
            reason_code=reason_code,
            note=note,
        )
    )
    return _ok(_serialize_action(action))


def radar_snooze_action(
    action_id: int,
    until: str = Query(..., description="延后到 YYYY-MM-DDTHH:MM"),
    _user: dict = Depends(_require_radar_write),
    db: Session = Depends(get_db),
):
    """延后行动"""
    from datetime import datetime
    from app.insight.customer_radar_service import snooze_action, _serialize_action
    uid = _get_user_id(_user)
    until_dt = datetime.fromisoformat(until)
    action = _run_radar_action_mutation(
        lambda: snooze_action(db, action_id, uid, until_dt)
    )
    return _ok(_serialize_action(action))


def radar_action_feedback(
    action_id: int,
    body: dict,
    _user: dict = Depends(_require_radar_write),
    db: Session = Depends(get_db),
):
    """提交反馈（useful/not_useful）"""
    from app.insight.customer_radar_service import submit_feedback, _serialize_action
    uid = _get_user_id(_user)
    action = _run_radar_action_mutation(
        lambda: submit_feedback(
            db,
            action_id,
            body.get("feedback", ""),
            body.get("note"),
            uid,
        )
    )
    return _ok(_serialize_action(action))


def radar_profile_detail(
    customer_id: int,
    _user: dict = Depends(_require_radar_read),
    db: Session = Depends(get_db),
):
    """画像详情 + 最近事件 + 今日行动"""
    from app.insight.customer_profile_service import get_profile
    from app.insight.customer_radar_service import _serialize_action
    from app.customer.access_service import apply_record_access
    from app.customer.logical_customer_service import logical_root_predicate
    from app.customer.models import CustomerAction, CustomerEvent

    access = _customer_radar_access(db, customer_id, _user)
    customer_id = access.customer_id

    profile = get_profile(db, customer_id, access=access)
    if not profile:
        raise HTTPException(status_code=404, detail="画像不存在")

    # 最近事件
    events = [
        {
            "id": e.id,
            "event_type": e.event_type,
            "event_source": e.event_source,
            "event_title": e.event_title,
            "event_summary": e.event_summary,
            "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None,
        }
        for e in apply_record_access(
            db.query(CustomerEvent),
            CustomerEvent,
            access,
        ).order_by(CustomerEvent.occurred_at.desc()).limit(20).all()
    ]

    # 今日行动
    today = beijing_today()
    action = db.query(CustomerAction).filter(
        logical_root_predicate(CustomerAction, "action", customer_id),
        CustomerAction.owner_user_id == access.actor_user_id,
        CustomerAction.action_date == today,
    ).first()

    return _ok({
        "profile": profile,
        "active_action": _serialize_action(action) if action else None,
        "recent_events": events,
    })


def radar_profile_sources(
    customer_id: int,
    source_type: Optional[str] = Query(None, description="opportunity/event/note"),
    _user: dict = Depends(_require_radar_read),
    db: Session = Depends(get_db),
):
    """原始记录（抽屉用）"""
    from app.insight.customer_source_service import get_source_records
    access = _customer_radar_access(db, customer_id, _user)
    return _ok(get_source_records(
        db,
        access.customer_id,
        source_type,
        access=access,
    ))


def radar_add_note(
    customer_id: int,
    body: dict,
    _user: dict = Depends(_require_radar_write),
    db: Session = Depends(get_db),
):
    """添加手动备注"""
    from app.insight.customer_source_service import add_manual_note
    access = _customer_radar_access(db, customer_id, _user)
    uid = _get_user_id(_user)
    note_text = body.get("note", "").strip()
    if not note_text:
        raise HTTPException(status_code=400, detail="备注内容不能为空")
    annotation = add_manual_note(
        db,
        access.customer_id,
        note_text,
        uid,
        access=access,
    )
    return _ok({"id": annotation.id, "annotation_type": annotation.annotation_type}, code=201)


def radar_refresh_actions(
    _user: dict = Depends(_require_radar_write),
    db: Session = Depends(get_db),
):
    """重新生成今日推荐"""
    from app.insight.customer_radar_service import generate_daily_actions, get_daily_focus
    uid = _get_user_id(_user)
    generate_daily_actions(db, uid)
    return _ok(get_daily_focus(db, uid))
