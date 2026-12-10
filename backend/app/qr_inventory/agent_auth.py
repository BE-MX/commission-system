"""Machine auth for the warehouse label print agent (红线 3 白名单：无用户身份，凭 token 的 SHA-256 列表校验).

Settings.QR_PRINT_AGENT_TOKEN_HASHES accepts several hashes so a token can be rotated:
add the new hash, update the warehouse PC, then remove the old hash.
"""

import hashlib
import hmac
import re

from fastapi import Header, HTTPException

from app.core.config import get_settings


def _require_print_agent(x_print_agent_token: str | None = Header(default=None)) -> None:
    raw = get_settings().QR_PRINT_AGENT_TOKEN_HASHES
    hashes = [value.strip().lower() for value in raw.split(",") if re.fullmatch(r"[0-9a-fA-F]{64}", value.strip())]
    if not hashes or not x_print_agent_token or not 24 <= len(x_print_agent_token) <= 512:
        raise HTTPException(status_code=401, detail="打印小程序凭证无效")
    digest = hashlib.sha256(x_print_agent_token.encode("utf-8")).hexdigest()
    matched = False
    for expected in hashes:
        matched = hmac.compare_digest(digest, expected) or matched
    if not matched:
        raise HTTPException(status_code=401, detail="打印小程序凭证无效")
