"""An external test source can submit only to its own dedicated office channel."""
import base64
from binascii import Error as Base64Error
from hashlib import sha256
from hmac import compare_digest
import re
from threading import Lock

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.time import beijing_now
from app.invoice_shipping import print_queue
from app.invoice_shipping.models import PrintChannel, PrintDevice, PrintJob

MAX_PDF = 8 * 1024 * 1024
_render_count_lock = Lock()
_render_count = 0


class Lookup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reference: str = Field(pattern=r"^[0-9a-f]{32}$")


class ResultLookup(Lookup):
    sha256: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")


class Submission(Lookup):
    pdf: str = Field(min_length=8, max_length=4 * ((MAX_PDF + 2) // 3), repr=False)


def authenticate(db, authorization):
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() == "bearer" and re.fullmatch("src_[0-9a-f]{64}", token):
        digest = sha256(token.encode()).hexdigest()
        with db.begin():
            code = db.scalar(select(PrintChannel.carrier).where(PrintChannel.submit_key_hash == digest))
        if code and code not in ("DHL", "FEDEX", "SERVER"):
            return code, digest
    raise HTTPException(401, "测试站提交密钥无效。")


def _channel(db, identity):
    code, digest = identity
    channel = print_queue.lock_channel(db, code)
    if not compare_digest(channel.submit_key_hash or "", digest):
        raise HTTPException(401, "提交密钥已更换。")
    return channel


def _ready(db, channel):
    if channel.is_paused or not channel.device_id:
        return False
    device = db.get(PrintDevice, (channel.carrier, channel.device_id))
    return (print_queue.test_ready(device, beijing_now()) and
            not print_queue.outstanding(db, channel.carrier))


def source(db, identity):
    with db.begin():
        channel = db.get(PrintChannel, identity[0])
        if not channel or not compare_digest(channel.submit_key_hash or "", identity[1]):
            raise HTTPException(401, "提交密钥已更换。")
        return {"channel": channel.carrier, "paused": channel.is_paused, "ready": _ready(db, channel)}


def _summary(job):
    return {"id": job.id, "reference": job.external_ref, "channel": job.channel_code, "status": job.status}


def _lookup(db, code, reference):
    return db.scalar(select(PrintJob).where(PrintJob.channel_code == code, PrintJob.external_ref == reference))


def result(db, identity, body):
    with db.begin():
        channel = _channel(db, identity)
        print_queue.expire_test(db, channel.carrier)
        job = _lookup(db, channel.carrier, body.reference)
        if not job:
            raise HTTPException(404, "本渠道没有这项任务。")
        if body.sha256 and not compare_digest(job.source_version, body.sha256):
            raise HTTPException(409, "此任务编号对应的标签内容不同。")
        return _summary(job)


def _enqueue(db, identity, reference, digest, label=None):
    with db.begin():
        channel = _channel(db, identity)
        job = _lookup(db, channel.carrier, reference)
        if job:
            if not compare_digest(job.source_version, digest):
                raise HTTPException(409, "该任务编号已用于另一份标签。")
            return _summary(job)
        if not _ready(db, channel):
            raise HTTPException(409, "测试渠道已暂停、繁忙或暂无可接单的打印端。")
        if label is None:
            return None
        now = beijing_now()
        job = PrintJob(channel_code=channel.carrier, external_ref=reference, source_version=digest,
                       test_pdf=label, status="pending", created_at=now, updated_at=now)
        db.add(job)
        db.flush()
        return _summary(job)


def submit(db, identity, body):
    from app.invoice_shipping import center_pdf

    try:
        pdf = base64.b64decode(body.pdf, validate=True)
    except (Base64Error, ValueError):
        raise HTTPException(422, "标签文件编码无效。") from None
    if not pdf.startswith(b"%PDF-") or len(pdf) > MAX_PDF:
        raise HTTPException(422, "请提交不超过 8 MB 的 PDF 标签。")
    digest = sha256(pdf).hexdigest()
    existing = _enqueue(db, identity, body.reference, digest)
    if existing:
        return existing
    # Rendering is intentionally outside both transactions. Recheck key, owner,
    # pause and idempotency under the channel lock before persisting the label.
    global _render_count
    with _render_count_lock:
        if _render_count >= 2:
            raise HTTPException(429, "标签处理繁忙，本次未接收标签。")
        _render_count += 1
    try:
        label = center_pdf.prepare(pdf)
    except ValueError:
        raise HTTPException(422, "无法处理测试标签，请核对 PDF 内容、尺寸和页数。") from None
    finally:
        with _render_count_lock:
            _render_count -= 1
    return _enqueue(db, identity, body.reference, digest, label)
