"""跟进截图上传、原图存储和后台转写。

存储沿用 domestic/file_service。RapidOCR 在本机转写，后台任务使用独立数据库会话。
"""
import io
import json
import logging
import re
from datetime import timedelta
from email.utils import parsedate_to_datetime
from threading import Lock
from time import monotonic, sleep, time

import httpx
from PIL import Image
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.time import beijing_now
from app.domestic import file_service
from app.domestic_followup import screenshot_ocr
from app.domestic_followup.models import DomesticFollowup, DomesticFollowupAttachment

logger = logging.getLogger("commission")

_ocr_lock = Lock()
MAX_ATTACHMENTS = 9
MAX_UNBOUND_PER_DAY = 30  # 24 小时内上传后未绑定的截图上限，防孤儿文件堆积
_TRANSIENT_HTTP_STATUSES = {408, 429, 500, 502, 503, 504}


def upload(db: Session, user_id: int, filename: str, mime_type: str, content: bytes) -> DomesticFollowupAttachment:
    try:
        file_service.validate_upload(filename, mime_type or "", len(content))
    except file_service.FileValidationError as exc:
        raise ValueError(str(exc)) from exc
    try:  # 不信客户端 mime：解码一遍图片头，verify() 之后对象不可再用，重开一次读真实格式
        with Image.open(io.BytesIO(content)) as img:
            img.verify()
        with Image.open(io.BytesIO(content)) as img:
            image_format = img.format
            dimensions = img.size[::-1] if img.getexif().get(274) in (5, 6, 7, 8) else img.size
    except Exception as exc:  # noqa: BLE001 — 任何解码失败都按「不是图片」拒绝
        raise ValueError("只能上传图片截图") from exc
    if image_format not in {"PNG", "JPEG", "WEBP"}:
        raise ValueError("只支持 PNG / JPG / WEBP 截图")
    screenshot_ocr.validate_dimensions(*dimensions)
    recent_unbound = db.query(func.count(DomesticFollowupAttachment.id)).filter(
        DomesticFollowupAttachment.uploader_user_id == user_id,
        DomesticFollowupAttachment.followup_id.is_(None),
        DomesticFollowupAttachment.created_at >= beijing_now() - timedelta(days=1),
    ).scalar()
    if recent_unbound >= MAX_UNBOUND_PER_DAY:
        raise ValueError("今天还有很多截图没用上，请先保存或作废手上的草稿")
    rel_path = file_service.store_bytes(filename, content)
    att = DomesticFollowupAttachment(
        uploader_user_id=user_id, file_path=rel_path, file_name=(filename or "")[:255],
        mime_type=(mime_type or "")[:64], file_size=len(content),
    )
    db.add(att)
    db.flush()
    return att


def lock_rows(db: Session, followup_id: int, attachment_ids: list[int]) -> list[DomesticFollowupAttachment]:
    """Caller holds the parent record lock; lock exact PKs to avoid secondary-index gap cycles."""
    existing = db.query(DomesticFollowupAttachment.id).filter(
        DomesticFollowupAttachment.followup_id == followup_id).all()
    ids = sorted(set(attachment_ids) | {row[0] for row in existing})
    rows = []
    for attachment_id in ids:
        row = (db.query(DomesticFollowupAttachment).filter(DomesticFollowupAttachment.id == attachment_id)
               .populate_existing().with_for_update().first())
        if row is not None:
            rows.append(row)
    return rows


def bind(db: Session, user_id: int, followup_id: int, attachment_ids: list[int]) -> list[DomesticFollowupAttachment]:
    ids = list(dict.fromkeys(attachment_ids or []))
    if len(ids) > MAX_ATTACHMENTS:
        raise ValueError(f"一次最多 {MAX_ATTACHMENTS} 张截图")
    followup = (db.query(DomesticFollowup).filter(DomesticFollowup.id == followup_id)
                .populate_existing().with_for_update().first())
    if followup is None or followup.author_user_id != user_id or followup.status != "draft":
        raise PermissionError("只能给自己未确认的记录添加截图")
    # Both draft and edit paths lock the same ordered attachment rows before checking ownership.
    rows = lock_rows(db, followup_id, ids)
    by_id = {row.id: row for row in rows}
    for seq, att_id in enumerate(ids, start=1):
        att = by_id.get(att_id)
        if att is None:
            raise LookupError("截图不存在或已失效，请重新上传")
        if att.uploader_user_id != user_id:
            raise PermissionError("不能使用他人上传的截图")
        if att.followup_id not in (None, followup_id):
            raise PermissionError("该截图已用于另一条记录，请重新上传")
        att.followup_id = followup_id
        att.seq = seq
    for stale in rows:
        if stale.followup_id == followup_id and stale.id not in ids:
            stale.followup_id = None
    db.flush()
    return [by_id[i] for i in ids]


def list_for(db: Session, followup_ids: list[int]) -> dict[int, list[dict]]:
    rows = (
        db.query(DomesticFollowupAttachment)
        .filter(DomesticFollowupAttachment.followup_id.in_(followup_ids or [0]),
                DomesticFollowupAttachment.archived_at.is_(None))
        .order_by(DomesticFollowupAttachment.followup_id, DomesticFollowupAttachment.seq)
        .all()
    )
    grouped: dict[int, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row.followup_id, []).append(serialize(row))
    return grouped


def serialize(att: DomesticFollowupAttachment) -> dict:
    return {
        "id": att.id, "seq": att.seq, "file_name": att.file_name, "ocr_status": att.ocr_status,
        "ocr_text": att.ocr_text, "unreadable_note": att.unreadable_note,
    }


def read_bytes(att: DomesticFollowupAttachment) -> bytes:
    try:
        path = file_service.resolve_path(att.file_path)
    except file_service.FileValidationError as exc:
        raise ValueError(str(exc)) from exc
    if not path.is_file():
        raise LookupError("截图文件不存在")
    return path.read_bytes()


def parse_json(content: str) -> dict:
    value = re.sub(r"^```(?:json)?\s*|\s*```$", "", (content or "").strip(), flags=re.MULTILINE).strip()
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", value, re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


class IncompleteJsonOutput(ValueError):
    """The model stopped before returning a usable JSON object."""


def _http_retry_delay(response: httpx.Response) -> float:
    retry_after = response.headers.get("Retry-After", "").strip()
    if retry_after.isascii() and retry_after.isdigit():
        return max(1, int(retry_after)) if len(retry_after) <= 10 else float("inf")
    if retry_after:
        try:
            date = parsedate_to_datetime(retry_after)
            if date.tzinfo is not None:
                return max(1, date.timestamp() - time())
        except (ValueError, OverflowError, OSError):
            logger.warning("followup model returned an invalid Retry-After header")
            print("[domestic_followup] invalid Retry-After header", flush=True)
    return 1


def request_json(call, *, messages: list, timeout_sec: int, retry_instruction: str,
                 retry_http_errors: bool = False, **kwargs) -> tuple[dict, dict]:
    """Share one retry and the original deadline across HTTP and JSON failures."""
    deadline = monotonic() + timeout_sec
    for attempt in range(2):
        try:
            result = call(
                messages=messages, timeout_sec=timeout_sec, enforce_total_timeout=True,
                prefer_json_output=True, snapshot_mode="metadata", **kwargs,
            )
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            diagnostic = f"followup model HTTP status={status} preset={kwargs['preset_name']} attempt={attempt + 1}"
            logger.warning(diagnostic)
            print(f"[domestic_followup] {diagnostic}", flush=True)
            if attempt or not retry_http_errors or status not in _TRANSIENT_HTTP_STATUSES:
                raise
            delay = _http_retry_delay(exc.response)
            if deadline - monotonic() < delay + 1:
                raise
            sleep(delay)
            timeout_sec = int(deadline - monotonic())
            if timeout_sec <= 0:
                raise
            continue
        try:
            if result.get("finish_reason") in {"length", "max_tokens"}:
                raise IncompleteJsonOutput("model output reached the token limit")
            output = parse_json(result.get("content", ""))
            if not isinstance(output, dict):
                raise IncompleteJsonOutput("expected a JSON object")
            return output, result
        except (json.JSONDecodeError, IncompleteJsonOutput):
            diagnostic = (f"followup model output invalid preset={kwargs['preset_name']} log={result.get('log_id')} "
                          f"finish={result.get('finish_reason')} tokens={result.get('tokens_completion')}")
            logger.warning(diagnostic)
            print(f"[domestic_followup] {diagnostic}", flush=True)
            timeout_sec = int(deadline - monotonic())
            if attempt or timeout_sec <= 0:
                raise
            messages = [
                *messages[:-1],
                {"role": "system", "content": "上一轮未能返回完整 JSON。只输出一个完整的 JSON 对象。"
                                              + retry_instruction},
                messages[-1],
            ]


def has_transcript(att: DomesticFollowupAttachment) -> bool:
    return att.ocr_status == "done" and bool((att.ocr_text or "").strip())


def _save_transcript(db: Session, attachment_id: int, text: str | None, note: str | None) -> None:
    row = (db.query(DomesticFollowupAttachment).filter_by(id=attachment_id)
           .populate_existing().with_for_update().first())
    if row is not None and row.archived_at is None and not has_transcript(row):
        row.ocr_text = text
        row.unreadable_note = note
        row.ocr_status = "done" if text else "failed"
    db.commit()


def _ocr_one(db: Session, attachment_id: int, retry_failed: bool) -> None:
    att = db.get(DomesticFollowupAttachment, attachment_id, populate_existing=True)
    if att is None or att.archived_at is not None or has_transcript(att) or (
        att.ocr_status == "failed" and not retry_failed
    ):
        db.rollback()
        return
    content = read_bytes(att)
    db.commit()  # 推理前归还数据库连接，也不占用附件行锁。
    result = screenshot_ocr.inspect_screenshot(content)
    text = result.text.strip()
    note = result.unreadable_note
    # MySQL TEXT 按字节限制容量。保留原有字符上限并给多字节内容留足空间。
    bounded = text[:20000].encode("utf-8")[:60000].decode("utf-8", "ignore").rstrip()
    if bounded != text:
        note = "转写内容较长，末尾已截断，请核对原图。" + (note or "")
    if not bounded and not note:
        note = "未识别到可整理的文字，请核对原图。"
    _save_transcript(db, attachment_id, bounded or None, (note or "")[:500] or None)


def run_ocr(attachment_ids: list[int], session_factory=SessionLocal, *, retry_failed: bool = False) -> None:
    """上传和整理可同时请求同一截图。单进程串行复用模型，已完成的转写直接使用。"""
    with session_factory() as db:
        for attachment_id in attachment_ids:
            with _ocr_lock:
                try:
                    _ocr_one(db, attachment_id, retry_failed)
                except Exception as exc:  # noqa: BLE001 — 单张失败不影响其他截图
                    logger.warning("followup OCR failed id=%s: %s", attachment_id, type(exc).__name__)
                    try:
                        db.rollback()
                        _save_transcript(db, attachment_id, None, "截图识别失败，请核对原图。")
                    except Exception as mark_exc:  # noqa: BLE001 — 后续图片仍可尝试
                        logger.warning("followup OCR status write failed id=%s: %s",
                                       attachment_id, type(mark_exc).__name__)
                        db.rollback()
