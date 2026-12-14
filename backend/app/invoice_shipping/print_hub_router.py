"""Machine-only endpoints. Per-role assistant keys replace employee sessions."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.response import ok
from app.invoice.read_authority import PRIVATE_HEADERS
from app.invoice_shipping import print_hub as hub, print_queue

router = APIRouter()


def _require_assistant(request: Request, response: Response):
    response.headers.update(PRIVATE_HEADERS)
    if request.url.scheme != "https":
        raise HTTPException(403, "请使用 HTTPS 连接方舟打印助手。")
    return hub.authenticate(request.headers.get("authorization", ""))


@router.post("/status")
def status(body: hub.Device, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role)
    return ok(hub.status(db, role))


@router.post("/heartbeat")
def heartbeat(body: hub.Device, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role)
    hub.heartbeat(db, body)
    return ok({})


@router.post("/pause")
def pause(body: hub.Pause, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, ("SERVER",))
    hub.pause(db, body)
    return ok({})


@router.post("/cancel")
def cancel(body: hub.JobRequest, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, ("SERVER",))
    print_queue.cancel(db, body)
    return ok({})


@router.post("/claim")
def claim(body: hub.Device, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, hub.CARRIERS)
    return ok({"job": print_queue.claim(db, body)})


@router.post("/finish")
def finish(body: hub.Finish, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, hub.CARRIERS)
    print_queue.finish(db, body)
    return ok({})
