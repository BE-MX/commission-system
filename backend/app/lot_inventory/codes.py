"""Shared production-batch validation, label generation and verification."""

import hashlib
import hmac
import re

from app.core.config import get_settings

PREFIX = "ARK-LOT:"
BATCH = re.compile(r"[A-Z0-9][A-Z0-9-]{0,23}")
SKU = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
CHECK = re.compile(r"[0-9a-fA-F]{4}")


def normalize_batch(raw: str) -> str:
    value = (raw or "").strip().upper()
    if not BATCH.fullmatch(value):
        raise ValueError("生产批次号最多 24 位，只能使用字母、数字和连字符，且以字母或数字开头")
    return value


def _digest(value: str, secret: str) -> str:
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()[:4]


def make_code(sku_code: str, batch: str) -> str:
    if not SKU.fullmatch(sku_code):
        raise ValueError("该 SKU 编码无法生成批次标签，请先核对商品目录")
    body = f"{sku_code}:{normalize_batch(batch)}"
    return f"{PREFIX}{body}:{_digest(body, get_settings().QR_SIGN_SECRET)}"


def parse_code(raw: str) -> tuple[str, str]:
    value = (raw or "").strip()
    if value.upper().startswith(("U-", "L-", "S-", "D-", "O-")):
        raise ValueError("旧标签，请按实物换新标签")
    parts = value.split(":")
    if len(parts) != 4 or parts[0].upper() != "ARK-LOT" or not SKU.fullmatch(parts[1]) or not CHECK.fullmatch(parts[3]):
        raise ValueError("请扫描有效的批次标签")
    _, sku_code, batch, check = parts
    batch = normalize_batch(batch)
    settings = get_settings()
    valid = [hmac.compare_digest(check.lower(), _digest(f"{sku_code}:{batch}", secret))
             for secret in (settings.QR_SIGN_SECRET, settings.QR_SIGN_SECRET_LEGACY) if secret]
    if not any(valid):
        raise ValueError("批次标签校验失败，请重新扫码或核对标签")
    return sku_code, batch
