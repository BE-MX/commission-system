"""Machine-only endpoints. Per-role assistant keys replace employee sessions."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.response import ok
from app.invoice.read_authority import PRIVATE_HEADERS
from app.invoice_shipping import print_center, print_hub as hub, print_queue


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def private(request: Request):
            try:
                return await handler(request)
            except RequestValidationError:
                # The default response includes input values, potentially a pasted key or receipt.
                raise HTTPException(422, "请检查打印助手提交的字段和版本。", headers=PRIVATE_HEADERS) from None

        return private


router = APIRouter(route_class=PrivateRoute)


def _bearer(request: Request, response: Response):
    response.headers.update(PRIVATE_HEADERS)
    if request.url.scheme != "https":
        raise HTTPException(403, "请使用 HTTPS 连接方舟打印助手。")
    return request.headers.get("authorization", "")


def _require_assistant(authorization=Depends(_bearer), db: Session = Depends(get_db)):
    return hub.authenticate(db, authorization)


# Machine credentials are intentionally disjoint from employee and printer roles.
def _require_source(authorization=Depends(_bearer), db: Session = Depends(get_db)):
    return print_center.authenticate(db, authorization)


@router.post("/source")
def source(body: hub.Discovery, identity=Depends(_require_source), db: Session = Depends(get_db)):
    return ok(print_center.source(db, identity))


@router.post("/submit")
def submit(body: print_center.Submission, identity=Depends(_require_source), db: Session = Depends(get_db)):
    return ok(print_center.submit(db, identity, body))


@router.post("/result")
def result(body: print_center.ResultLookup, identity=Depends(_require_source), db: Session = Depends(get_db)):
    return ok(print_center.result(db, identity, body))


@router.post("/rotate-source")
def rotate_source(body: hub.Rotate, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, manager=True)
    return ok(hub.rotate_source(db, body))


@router.post("/channels")
def channels(body: hub.Discovery, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    return ok({"channels": hub.describe(hub.channels(db, role[0]))})


@router.post("/channel")
def channel(body: hub.Channel, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, manager=True)
    return ok(hub.save_channel(db, body))


@router.post("/rotate")
def rotate(body: hub.Rotate, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, manager=True)
    return ok(hub.rotate(db, body))


@router.post("/route")
def route(body: hub.Route, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, manager=True)
    hub.route(db, body)
    return ok({})


@router.post("/status")
def status(body: hub.Device, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role)
    return ok(hub.status(db, role[0]))


@router.post("/heartbeat")
def heartbeat(body: hub.Device, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role)
    hub.heartbeat(db, body)
    return ok({})


@router.post("/pause")
def pause(body: hub.Pause, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, manager=True)
    hub.pause(db, body)
    return ok({})


@router.post("/cancel")
def cancel(body: hub.JobRequest, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, manager=True)
    print_queue.cancel(db, body)
    return ok({})


@router.post("/claim")
def claim(body: hub.Device, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, manager=False)
    return ok({"job": print_queue.claim(db, body)})


@router.post("/finish")
def finish(body: hub.Finish, role=Depends(_require_assistant), db: Session = Depends(get_db)):
    hub.authorize(body, role, manager=False)
    print_queue.finish(db, body)
    return ok({})
