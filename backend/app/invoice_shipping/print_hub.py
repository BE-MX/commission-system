"""Authenticated machine status, printer ownership and channel controls."""
from hmac import compare_digest
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.config import get_settings
from app.core.time import beijing_now, to_beijing_time
from app.invoice_shipping import print_queue
from app.invoice_shipping.models import PrintChannel, PrintDevice, PrintJob, Shipment

CARRIERS = ("DHL", "FEDEX")


class Device(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    role: Literal["SERVER", "DHL", "FEDEX"]
    device_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    device_name: str = Field(min_length=1, max_length=128)
    printer: str = Field(max_length=255)
    error: str = Field(max_length=200)
    paused: bool
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$", max_length=32)


class Pause(Device):
    carrier: Literal["DHL", "FEDEX"]
    hold: bool


class JobRequest(Device):
    id: int = Field(gt=0, le=2**63 - 1)


class Finish(JobRequest):
    receipt: str = Field(pattern=r"^[0-9a-f]{64}$", repr=False)
    sent: bool
    message: str = Field(max_length=300)


def authenticate(authorization):
    settings = get_settings()
    keys = {"SERVER": settings.PRINT_SERVER_KEY, "DHL": settings.PRINT_DHL_KEY, "FEDEX": settings.PRINT_FEDEX_KEY}
    if len(set(keys.values())) != 3 or any(
        not 32 <= len(key) <= 256 or not key.isascii() or not key.isprintable() or " " in key for key in keys.values()
    ):
        raise HTTPException(503, "请管理员检查方舟打印助手的三组独立密钥。")
    scheme, _, token = authorization.partition(" ")
    matched = [role for role, key in keys.items() if compare_digest(token.encode(), key.encode())]
    if scheme.lower() != "bearer" or not matched:
        raise HTTPException(401, "打印助手身份验证失败。")
    return matched[0]


def authorize(body, identity, allowed=("SERVER", *CARRIERS)):
    if body.role != identity or identity not in allowed:
        raise HTTPException(403, "当前打印助手无权执行此操作。")
    if identity == "SERVER" and body.printer:
        raise HTTPException(422, "管理端不能指定打印机。")
    # A client diagnostic must never persist its credentials or delivery receipt.
    values = (body.device_id, body.device_name, body.printer, body.error, getattr(body, "message", ""))
    settings = get_settings()
    private = (settings.PRINT_SERVER_KEY, settings.PRINT_DHL_KEY, settings.PRINT_FEDEX_KEY,
               getattr(body, "receipt", None))
    if any(not text.isprintable() or any(key and key in text for key in private) for text in values):
        raise HTTPException(422, "设备信息或诊断提示含有不允许的内容。")


def heartbeat(db, body):
    carrier = body.role if body.role in CARRIERS else None
    with db.begin():
        if not get_settings().SHIPPING_SANDBOX:
            print_queue.expire(db, carrier)
    with db.begin():
        channel = print_queue.lock_channel(db, carrier) if carrier else None
        device = db.get(PrintDevice, (body.role, body.device_id), with_for_update=True)
        if device is None:
            device = PrintDevice(role=body.role, device_id=body.device_id)
            db.add(device)
        now = beijing_now()
        device.last_seen, device.device_name, device.printer = now, body.device_name, body.printer
        device.error, device.is_paused, device.version = body.error, body.paused, body.version
        if channel is not None and channel.device_id != device.device_id and print_queue.ready(device, now):
            owner = db.get(PrintDevice, (carrier, channel.device_id)) if channel.device_id else None
            if not print_queue.ready(owner, now):
                channel.device_id = device.device_id


def pause(db, body):
    with db.begin():
        channel = print_queue.lock_channel(db, body.carrier)
        channel.is_paused = body.hold
        channel.changed_at = beijing_now()
        channel.changed_by_device_id = body.device_id


def status(db, identity):
    now = beijing_now()
    carriers = CARRIERS if identity == "SERVER" else (identity,)
    devices = select(PrintDevice).order_by(PrintDevice.role, PrintDevice.last_seen.desc())
    if identity != "SERVER":
        devices = devices.where(PrintDevice.role == identity)
    channels = {row.carrier: row for row in db.scalars(select(PrintChannel).where(PrintChannel.carrier.in_(carriers)))}
    jobs = []
    sandbox = get_settings().SHIPPING_SANDBOX
    if not sandbox:
        query = select(PrintJob, Shipment.carrier, Shipment.tracking_no).join(Shipment).where(
            Shipment.sandbox.is_(False), Shipment.carrier.in_(carriers))
        pending = query.where(PrintJob.status.in_(("pending", "printing"))).order_by(PrintJob.id)
        recent = query.where(PrintJob.status.in_(("sent", "failed", "cancelled"))).order_by(PrintJob.id.desc()).limit(50)
        for batch in (pending, recent):
            jobs.extend({
                "id": job.id, "carrier": carrier, "tracking_no": tracking or "", "printer": job.printer or "",
                "status": job.status, "error": job.error or "", "device_name": job.device_name or "",
                "created_at": to_beijing_time(job.created_at), "updated_at": to_beijing_time(job.updated_at),
            } for job, carrier, tracking in db.execute(batch))
    return {
        "sandbox": sandbox, "jobs": jobs,
        "paused": {channel.carrier: channel.is_paused for channel in channels.values()},
        "devices": [{
            "device_id": device.device_id, "device_name": device.device_name, "role": device.role,
            "printer": device.printer, "error": device.error, "paused": device.is_paused,
            "last_seen": to_beijing_time(device.last_seen),
            "online": device.last_seen > now - print_queue.ONLINE_WINDOW,
            "assigned": device.role in channels and channels[device.role].device_id == device.device_id,
        } for device in db.scalars(devices)],
    }
