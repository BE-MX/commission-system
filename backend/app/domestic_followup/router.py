"""内贸客户跟进 API（/api/domestic-followup）。业务逻辑全在 service 层（红线 2）。"""
from contextlib import contextmanager
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.auth.dependencies import require_permission
from app.core.database import get_db
from app.core.response import ok
from app.core.time import beijing_today
from app.domestic_followup import (
    ai_parse_service, attachment_service, collaboration_router, config_service, customer_overview_router,
    dict_service, edit_service, followup_service, insight_router, jobs, prep_router, recording_organize_service,
    recording_service, stats_router, task_service, template_router, visibility,
)
from app.domestic_followup.schemas import (
    ActionCancelIn, ActionCompleteIn, ActionUpdateIn, ConfirmIn, DirectSaveIn, DraftCreateIn, EditFollowupIn,
    ItemResolveIn, ProspectIn, ReceiptOkIn, SnoozeIn, TransferIn,
)

router = APIRouter()
router.include_router(customer_overview_router.router)
router.include_router(collaboration_router.router)
router.include_router(stats_router.router)
router.include_router(insight_router.router)
router.include_router(template_router.router)
router.include_router(prep_router.router)
_require_read = require_permission("domestic_followup:read")
_require_write = require_permission("domestic_followup:write")
_require_admin = require_permission("domestic_followup:admin")
MAX_UPLOAD = 10 * 1024 * 1024


@contextmanager
def _errors(db: Session | None = None):
    try:
        yield
    except followup_service.ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (KeyError, IndexError):
        raise  # LookupError 的子类，属于代码 bug，不伪装成 404
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except visibility.ProspectDuplicateError as exc:
        if db is not None:
            db.rollback()
        raise HTTPException(status_code=409, detail={"message": str(exc), "matches": exc.matches}) from exc
    except ValueError as exc:
        if db is not None:
            db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _submit_job(fn, *args) -> None:
    jobs.submit(fn, *args)  # 运行时取 jobs.submit，测试可替换为同步记录


@router.get("/config")
def get_config(db: Session = Depends(get_db), _user=Depends(_require_read)):
    return ok(config_service.get_config(db))


@router.put("/config")
def put_config(changes: dict, db: Session = Depends(get_db), user=Depends(_require_admin)):
    with _errors(db):
        return ok(config_service.update_config(db, changes, visibility.uid(user)))


@router.get("/dicts")
def dicts(db: Session = Depends(get_db), _user=Depends(_require_read)):
    return ok(dict_service.load_values(db))


@router.get("/users")
def search_users(q: str = Query("", max_length=30), db: Session = Depends(get_db), _user=Depends(_require_write)):
    return ok(task_service.search_users(db, q))


@router.get("/customers/search")
def search_customers(q: str = Query("", max_length=60), db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(visibility.search_customers(db, user, q))


@router.post("/customers/prospect")
def create_prospect(payload: ProspectIn, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        return ok(visibility.create_prospect(db, user, payload), message="已建潜在客户")


@router.get("/customers/{customer_id}/timeline")
def timeline(customer_id: int, offset: int = Query(0, ge=0), event_type: str = Query("all", pattern="^(all|followup|shipment)$"),
             db: Session = Depends(get_db), user=Depends(_require_read)):
    with _errors():
        return ok(followup_service.timeline(db, user, customer_id, offset=offset, event_type=event_type))


@router.post("/attachments")
def upload_attachment(background: BackgroundTasks, file: UploadFile = File(...),
                      db: Session = Depends(get_db), user=Depends(_require_write)):
    content = file.file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise HTTPException(status_code=400, detail="截图不能超过 10MB")
    with _errors(db):
        att = attachment_service.upload(db, visibility.uid(user), file.filename or "", file.content_type or "", content)
        db.commit()
        background.add_task(_submit_job, attachment_service.run_ocr, [att.id])
        return ok(attachment_service.serialize(att))


@router.get("/attachments/{attachment_id}/file")
def attachment_file(attachment_id: int, db: Session = Depends(get_db), user=Depends(_require_read)):
    with _errors():
        path, mime = followup_service.attachment_file(db, user, attachment_id)
    return FileResponse(path, media_type=mime)


@router.post("/recordings")
def upload_recording(file: UploadFile = File(...), followup_id: int | None = Form(None, gt=0),
                     hotwords: str | None = Form(None, max_length=500),
                     db: Session = Depends(get_db), user=Depends(_require_write)):
    content = file.file.read(recording_service.MAX_BYTES + 1)
    if len(content) > recording_service.MAX_BYTES:
        raise HTTPException(status_code=400, detail="录音不能超过 200MB")
    with _errors(db):
        row = recording_service.upload(db, user, file.filename or "", file.content_type or "", content,
                                       followup_id=followup_id, hotwords=hotwords)
        db.commit()
        return ok(recording_service.serialize(row, queue_position=recording_service.queue_position(db, row)),
                  message="录音已上传，转写排队中")


@router.get("/recordings/{recording_id}")
def recording_detail(recording_id: int, db: Session = Depends(get_db), user=Depends(_require_read)):
    with _errors():
        return ok(recording_service.detail(db, user, recording_id))


@router.get("/recordings/{recording_id}/transcript.txt")
def recording_transcript(recording_id: int, db: Session = Depends(get_db), user=Depends(_require_read)):
    with _errors():
        content, filename = recording_service.transcript_download(db, user, recording_id)
    return Response(content, media_type="text/plain; charset=utf-8", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        "Cache-Control": "private, no-store",
    })


@router.post("/recordings/{recording_id}/retry")
def retry_recording(recording_id: int, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        row = recording_service.retry(db, user, recording_id)
        db.commit()
        return ok(recording_service.serialize(row), message="已重新排队")


@router.post("/recordings/{recording_id}/organize")
def organize_recording(recording_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
                       user=Depends(_require_write)):
    with _errors(db):
        row = recording_organize_service.start(db, user, recording_id)
    background.add_task(_submit_job, recording_organize_service.run, row.id)
    return ok(recording_service.serialize(row), message="AI 整理中")


@router.post("/followups")
def direct_save(payload: DirectSaveIn, background: BackgroundTasks, db: Session = Depends(get_db),
                user=Depends(_require_write)):
    with _errors(db):
        followup, pending_ocr = followup_service.direct_save(db, user, payload)
    if pending_ocr:
        # 响应发出后才排进有界线程池（jobs，上限 3），不占 Starlette 共享线程池等 AI
        background.add_task(_submit_job, attachment_service.run_ocr, pending_ocr)
    return ok(followup_service.serialize(db, followup), message="跟进已保存")


@router.get("/followups")
def list_followups(customer_id: int | None = None, mine: bool = False, page: int = Query(1, ge=1),
                   page_size: int = Query(20, ge=1, le=100), author_user_id: int | None = Query(None, ge=1),
                   keyword: str = Query("", max_length=100), date_from: date | None = None,
                   date_to: date | None = None, potential_only: bool = False,
                   db: Session = Depends(get_db), user=Depends(_require_read)):
    with _errors():
        return ok(followup_service.list_followups(db, user, customer_id=customer_id, mine=mine,
                                                  page=page, page_size=page_size, author_user_id=author_user_id,
                                                  keyword=keyword, date_from=date_from, date_to=date_to,
                                                  potential_only=potential_only))


@router.get("/followups/authors")
def list_followup_authors(potential_only: bool = False, db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(followup_service.list_authors(db, user, potential_only=potential_only))


@router.get("/followups/{followup_id}")
def followup_detail(followup_id: int, db: Session = Depends(get_db), user=Depends(_require_read)):
    with _errors():
        return ok(edit_service.detail(db, user, followup_id))


@router.get("/followups/{followup_id}/history")
def followup_history(followup_id: int, db: Session = Depends(get_db), user=Depends(_require_read)):
    with _errors():
        return ok(edit_service.history(db, user, followup_id))


@router.put("/followups/{followup_id}")
def edit_followup(followup_id: int, payload: EditFollowupIn, background: BackgroundTasks,
                  db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        row, pending_ocr = edit_service.update(db, user, followup_id, payload)
    if pending_ocr:
        background.add_task(_submit_job, attachment_service.run_ocr, pending_ocr)
    return ok(followup_service.serialize(db, row), message="跟进已修改")


@router.post("/drafts")
def create_draft(payload: DraftCreateIn, background: BackgroundTasks, db: Session = Depends(get_db),
                 user=Depends(_require_write)):
    with _errors(db):
        followup, created = followup_service.create_draft(db, user, payload)
    if created:
        background.add_task(_submit_job, ai_parse_service.run_parse, followup.id, user)
    return ok(followup_service.serialize(db, followup))


@router.get("/drafts")
def list_drafts(potential_only: bool = False, db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(followup_service.list_drafts(db, user, potential_only=potential_only))


@router.get("/drafts/{followup_id}")
def get_draft(followup_id: int, db: Session = Depends(get_db), user=Depends(_require_read)):
    with _errors():
        return ok(followup_service.get_draft(db, user, followup_id))


@router.post("/drafts/{followup_id}/confirm")
def confirm_draft(followup_id: int, payload: ConfirmIn, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        followup = followup_service.confirm_draft(db, user, followup_id, payload)
    return ok(followup_service.serialize(db, followup), message="跟进已确认")


@router.delete("/drafts/{followup_id}")
def discard_draft(followup_id: int, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        followup_service.discard_draft(db, user, followup_id)
    return ok(None, message="草稿已作废")


@router.get("/tasks")
def list_tasks(scope: str = Query("mine", pattern="^(mine|visible)$"), status: str = "todo",
               task_type: str | None = None, customer_id: int | None = None,
               due: str = Query("today", pattern="^(today|upcoming|all)$"), page: int = Query(1, ge=1), potential_only: bool = False,
               page_size: int = Query(50, ge=1, le=200), db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(task_service.list_tasks(db, user, scope=scope, status=status, task_type=task_type,
                                      customer_id=customer_id, due=due, page=page, page_size=page_size,
                                      potential_only=potential_only))


@router.get("/tasks/summary")
def task_summary(potential_only: bool = False, db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(task_service.summary(db, user, potential_only=potential_only))


@router.post("/tasks/{task_id}/snooze")
def snooze(task_id: int, payload: SnoozeIn, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        task = task_service.snooze(db, user, task_id, days=payload.days)
        db.commit()
    return ok({"id": task.id, "due_date": task.due_date.isoformat()}, message="已顺延")


@router.post("/tasks/{task_id}/complete")
def complete_action(task_id: int, payload: ActionCompleteIn, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        task = task_service.complete_action(db, user, task_id, payload.note)
        db.commit()
    return ok(task_service.serialize_tasks(db, [task], beijing_today())[0], message="行动待办已完成")


@router.delete("/tasks/{task_id}")
def delete_task(task_id: int, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        task = task_service.delete_task(db, user, task_id)
        db.commit()
    return ok({"id": task.id, "status": task.status}, message="待办已删除")


@router.put("/tasks/{task_id}")
def update_action(task_id: int, payload: ActionUpdateIn, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        task = task_service.update_action(db, user, task_id, due_date=payload.due_date, title=payload.title)
        db.commit()
    return ok(task_service.serialize_tasks(db, [task], beijing_today())[0], message="行动待办已修改")


@router.post("/tasks/{task_id}/cancel")
def cancel_action(task_id: int, payload: ActionCancelIn, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        task = task_service.cancel_action(db, user, task_id, payload.reason)
        db.commit()
    return ok(task_service.serialize_tasks(db, [task], beijing_today())[0], message="行动待办已取消")


@router.post("/tasks/{task_id}/receipt-ok")
def receipt_ok(task_id: int, payload: ReceiptOkIn, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        followup = followup_service.quick_receipt_ok(db, user, task_id, payload.request_id)
    return ok(followup_service.serialize(db, followup), message="已记录回访")


@router.get("/items")
def list_items(status: str = "open", kind: str | None = None, category: str | None = None,
               customer_id: int | None = None, mine: bool = False, page: int = Query(1, ge=1), potential_only: bool = False,
               page_size: int = Query(50, ge=1, le=200), db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(task_service.list_items(db, user, status=status, kind=kind, category=category,
                                      customer_id=customer_id, mine=mine, page=page, page_size=page_size,
                                      potential_only=potential_only))


@router.post("/items/{item_id}/resolve")
def resolve_item(item_id: int, payload: ItemResolveIn, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        item = task_service.resolve_item(db, user, item_id, status=payload.status, resolution=payload.resolution)
        db.commit()
    return ok(followup_service.serialize_item(item), message="已处理")


@router.post("/items/{item_id}/transfer")
def transfer_item(item_id: int, payload: TransferIn, db: Session = Depends(get_db), user=Depends(_require_write)):
    with _errors(db):
        item = task_service.transfer_item(db, user, item_id, payload.to_user_id, note=payload.note)
        db.commit()
    return ok(followup_service.serialize_item(item), message="已转交")
