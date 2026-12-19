"""Authenticated machine status, printer ownership and channel controls."""
from hashlib import sha256
from hmac import compare_digest
import re
from secrets import token_hex
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.time import beijing_now, to_beijing_time
from app.inventory.models import Warehouse
from app.invoice_shipping import print_queue, warehouse_queue
from app.invoice_shipping.models import PrintChannel, PrintDevice, PrintJob, Shipment

CARRIERS = ("DHL", "FEDEX")
Code = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_-]{0,7}$")]


class Discovery(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Device(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    role: Code
    _key_hash: str | None = PrivateAttr(default=None)
    device_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    device_name: str = Field(min_length=1, max_length=128)
    printer: str = Field(max_length=255)
    error: str = Field(max_length=200)
    paused: bool
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$", max_length=32)


class Pause(Device):
    carrier: Code
    hold: bool


class Rotate(Device):
    code: Code


class Channel(Rotate):
    name: str = Field(min_length=1, max_length=48)
    create: bool
    test_source: bool = False


class Route(Device):
    carrier: Literal["DHL", "FEDEX"]
    channel: Code


class JobRequest(Device):
    id: int = Field(gt=0, le=2**63 - 1)


class Finish(JobRequest):
    receipt: str = Field(pattern=r"^[0-9a-f]{64}$", repr=False)
    sent: bool
    message: str = Field(max_length=300)


def authenticate(db, authorization):
    settings = get_settings()
    keys = {"SERVER": settings.PRINT_SERVER_KEY, "DHL": settings.PRINT_DHL_KEY, "FEDEX": settings.PRINT_FEDEX_KEY}
    if len(set(keys.values())) != 3 or any(
        not 32 <= len(key) <= 256 or not key.isascii() or not key.isprintable() or " " in key for key in keys.values()
    ):
        raise HTTPException(503, "请管理员检查方舟打印助手的三组独立密钥。")
    scheme, _, token = authorization.partition(" ")
    matched = [role for role, key in keys.items() if compare_digest(token.encode(), key.encode())]
    if scheme.lower() == "bearer":
        if matched:
            return matched[0], None
        if re.fullmatch("[0-9a-f]{64}", token):
            digest = sha256(token.encode()).hexdigest()
            with db.begin():
                code = db.scalar(select(PrintChannel.carrier).where(PrintChannel.key_hash == digest))
            if code and code not in ("SERVER", *CARRIERS):
                return code, digest
    raise HTTPException(401, "打印助手身份验证失败。")


def authorize(body, identity, *, manager=None):
    role, body._key_hash = identity
    if body.role != role or (manager is not None and manager != (role == "SERVER")):
        raise HTTPException(403, "当前打印助手无权执行此操作。")
    if role == "SERVER" and body.printer:
        raise HTTPException(422, "管理端不能指定打印机。")
    # A client diagnostic must never persist its credentials or delivery receipt.
    values = (body.device_id, body.device_name, body.printer, body.error, getattr(body, "message", ""),
              getattr(body, "name", ""))
    settings = get_settings()
    private = (settings.PRINT_SERVER_KEY, settings.PRINT_DHL_KEY, settings.PRINT_FEDEX_KEY,
               getattr(body, "receipt", None))
    if any(not text.isprintable() or re.search("[0-9a-fA-F]{64}", text)
           or any(key and key in text for key in private) for text in values):
        raise HTTPException(422, "设备信息或诊断提示含有不允许的内容。")


def heartbeat(db, body):
    carrier = body.role if body.role != "SERVER" else None
    with db.begin():
        print_queue.expire(db, carrier)
    if carrier not in CARRIERS:
        with db.begin():
            print_queue.expire_test(db, carrier)
        with db.begin():
            warehouse_queue.expire(db, carrier)
    with db.begin():
        channel = print_queue.lock_binding(db, body) if carrier else None
        device = db.get(PrintDevice, (body.role, body.device_id), with_for_update=True)
        if device is None:
            device = PrintDevice(role=body.role, device_id=body.device_id)
            db.add(device)
        now = beijing_now()
        device.last_seen, device.device_name, device.printer = now, body.device_name, body.printer
        device.error, device.is_paused, device.version = body.error, body.paused, body.version
        if channel and channel.qr_warehouse_id is not None and not warehouse_queue.compatible(body.version):
            device.error = "仓库标签需要方舟打印助手 1.1.0 或更高版本。"
        if channel is not None and channel.device_id != device.device_id and print_queue.ready(device, now):
            owner = db.get(PrintDevice, (carrier, channel.device_id)) if channel.device_id else None
            ready = print_queue.test_ready if channel.submit_key_hash else print_queue.ready
            if ready(device, now) and not ready(owner, now):
                channel.device_id = device.device_id


def _changed(channel, body):
    channel.changed_at = beijing_now()
    channel.changed_by_device_id = body.device_id


def pause(db, body):
    with db.begin():
        channel = print_queue.lock_channel(db, body.carrier)
        channel.is_paused = body.hold
        _changed(channel, body)


def _issue_key(channel):
    key = token_hex(32)
    channel.key_hash = sha256(key.encode()).hexdigest()
    return {"key": key}


def _submit_key(channel):
    key = "src_" + token_hex(32)
    channel.submit_key_hash = sha256(key.encode()).hexdigest()
    return {"submit_key": key}


def rotate_source(db, body):
    with db.begin():
        channel = print_queue.lock_channel(db, body.code)
        if not channel.submit_key_hash:
            raise HTTPException(409, "只有专用测试渠道可重置提交密钥。")
        if not channel.is_paused or print_queue.outstanding(db, body.code):
            raise HTTPException(409, "请先暂停渠道并处理所有等待或打印中的任务。")
        _changed(channel, body)
        return _submit_key(channel)


def save_channel(db, body):
    if body.test_source and not body.create:
        raise HTTPException(409, "不能将已有渠道改为测试渠道。请新增专用渠道。")
    if body.code == "SERVER":
        raise HTTPException(422, "SERVER 为管理端保留代码。")
    try:
        with db.begin():
            if body.create:
                if body.code in CARRIERS:
                    raise HTTPException(409, "该代码已由预置渠道使用。")
                channel = PrintChannel(carrier=body.code, is_paused=True)
                if re.fullmatch(r"WH[1-9][0-9]*", body.code):
                    if body.test_source:
                        raise HTTPException(409, "仓库标签渠道不能用作外部测试渠道。")
                    warehouse = db.get(Warehouse, int(body.code[2:]))
                    if warehouse is None or not warehouse.active:
                        raise HTTPException(422, "二维码渠道请填写 WH 加有效仓库 ID，如 WH1。")
                    channel.qr_warehouse_id = warehouse.id
                db.add(channel)
                result = _issue_key(channel)
                if body.test_source:
                    result.update(_submit_key(channel))
            else:
                channel = print_queue.lock_channel(db, body.code)
                result = {}
            channel.display_name = body.name
            _changed(channel, body)
        return result
    except IntegrityError as exc:
        raise HTTPException(409, "渠道代码已存在，请刷新列表并选择其他代码。") from exc


def rotate(db, body):
    if body.code in (*CARRIERS, "SERVER"):
        raise HTTPException(409, "预置密钥由服务器配置管理。")
    with db.begin():
        channel = print_queue.lock_channel(db, body.code)
        if not channel.is_paused or print_queue.active(db, body.code):
            raise HTTPException(409, "请先暂停渠道并等待已领取的任务完成。")
        db.execute(delete(PrintDevice).where(PrintDevice.role == body.code))
        channel.device_id = None
        _changed(channel, body)
        return _issue_key(channel)


def route(db, body):
    with db.begin():
        # Consistent order also allows swapping the two built-in destinations.
        locked = {code: print_queue.lock_channel(db, code) for code in sorted({body.carrier, body.channel})}
        if locked[body.channel].submit_key_hash:
            raise HTTPException(409, "测试专用渠道不能接收正式面单。")
        if locked[body.channel].qr_warehouse_id is not None:
            raise HTTPException(409, "仓库标签渠道不能接收快递面单。")
        if locked[body.channel].is_paused:
            raise HTTPException(409, "请先恢复目标渠道，再切换打印渠道。")
        source = locked[body.carrier]
        source.route_to = body.channel if body.channel != body.carrier else None
        _changed(source, body)


def channels(db, identity):
    query = select(PrintChannel).order_by(PrintChannel.carrier)
    if identity != "SERVER":
        query = query.where(PrintChannel.carrier == identity)
    return {row.carrier: row for row in db.scalars(query)}


def describe(rows):
    return [{"code": code, "name": row.display_name or ("FedEx" if code == "FEDEX" else code),
             "paused": row.is_paused, "builtin": code in CARRIERS,
             **({"test_source": True} if row.submit_key_hash else {})} for code, row in rows.items()]


def status(db, identity):
    now = beijing_now()
    visible = channels(db, identity)
    routes = select(PrintChannel.carrier, PrintChannel.route_to).where(PrintChannel.carrier.in_(CARRIERS))
    destinations = {carrier: target or carrier for carrier, target in db.execute(routes)
                    if (target or carrier) in visible}
    devices = select(PrintDevice).order_by(PrintDevice.role, PrintDevice.last_seen.desc())
    if identity != "SERVER":
        devices = devices.where(PrintDevice.role == identity)
    jobs = []
    sandbox = get_settings().SHIPPING_SANDBOX
    query = select(PrintJob, Shipment.carrier, Shipment.tracking_no).outerjoin(Shipment)
    test = PrintJob.external_ref.is_not(None) & PrintJob.shipment_id.is_(None)
    query = query.where(test if sandbox else test | Shipment.sandbox.is_(False))
    if identity != "SERVER":
        query = query.where(print_queue.for_channel(identity))
    pending = query.where(PrintJob.status.in_(("pending", "printing"))).order_by(PrintJob.id)
    recent = query.where(PrintJob.status.in_(("sent", "failed", "cancelled"))).order_by(PrintJob.id.desc()).limit(50)
    for batch in (pending, recent):
        jobs.extend({
            "id": job.id, "carrier": carrier or "TEST", "channel": job.channel_code or carrier,
            "tracking_no": "TEST-" + job.external_ref[:12] if job.external_ref else tracking or "",
            "printer": job.printer or "", "status": job.status, "error": job.error or "", "device_name": job.device_name or "",
            "created_at": to_beijing_time(job.created_at), "updated_at": to_beijing_time(job.updated_at),
        } for job, carrier, tracking in db.execute(batch))
    jobs.extend(warehouse_queue.history(db, visible))
    return {
        "sandbox": sandbox, "jobs": jobs,
        "channels": describe(visible), "routes": destinations,
        "paused": {code: channel.is_paused for code, channel in visible.items()},
        "devices": [{
            "device_id": device.device_id, "device_name": device.device_name, "role": device.role,
            "printer": device.printer, "error": device.error, "paused": device.is_paused,
            "last_seen": to_beijing_time(device.last_seen),
            "online": device.last_seen > now - print_queue.ONLINE_WINDOW,
            "assigned": device.role in visible and visible[device.role].device_id == device.device_id,
        } for device in db.scalars(devices)],
    }
