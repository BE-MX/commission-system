from fastapi import APIRouter, Depends, Response

from app.auth.dependencies import require_permission
from app.core.response import ok
from app.shipping_calculator.service import load_calculator_files

router = APIRouter()


@router.get("/bundle")
def calculator_bundle(
    response: Response,
    _user=Depends(require_permission("tracking_calculator:read")),
):
    response.headers["Cache-Control"] = "private, no-store"
    return ok(load_calculator_files())
