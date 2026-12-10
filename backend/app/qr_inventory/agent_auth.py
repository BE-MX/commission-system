"""Machine auth for the warehouse label print agent (红线 3 白名单：无用户身份，凭 token 的 SHA-256 登记校验).

Settings.QR_PRINT_AGENT_TOKENS registers each agent as `<agent_key>=<warehouse_id>:<sha256>`, comma separated.
The token decides who the agent is and which warehouse it serves; nothing in the request body can claim
another identity. To rotate, register a second hash for the same agent_key, reinstall, then remove the old one.
"""

from dataclasses import dataclass
import hashlib
import hmac
import logging
import re

from fastapi import Header, HTTPException

from app.core.config import get_settings

logger = logging.getLogger(__name__)
ENTRY = re.compile(r"^([A-Za-z0-9_.-]{1,64})=(\d{1,18}):([0-9a-fA-F]{64})$")


@dataclass(frozen=True)
class PrintAgentPrincipal:
    agent_key: str
    warehouse_id: int


def registered_agents(raw: str) -> list[tuple[str, int, str]]:
    agents = []
    for value in (raw or "").split(","):
        value = value.strip()
        if not value:
            continue
        match = ENTRY.fullmatch(value)
        if not match:
            logger.warning("Ignoring malformed QR_PRINT_AGENT_TOKENS entry")
            print("Ignoring malformed QR_PRINT_AGENT_TOKENS entry", flush=True)
            continue
        agents.append((match.group(1), int(match.group(2)), match.group(3).lower()))
    return agents


def _require_print_agent(x_print_agent_token: str | None = Header(default=None)) -> PrintAgentPrincipal:
    agents = registered_agents(get_settings().QR_PRINT_AGENT_TOKENS)
    if not agents or not x_print_agent_token or not 24 <= len(x_print_agent_token) <= 512:
        raise HTTPException(status_code=401, detail="打印小程序凭证无效")
    digest = hashlib.sha256(x_print_agent_token.encode("utf-8")).hexdigest()
    found = None
    for agent_key, warehouse_id, expected in agents:
        if hmac.compare_digest(digest, expected) and found is None:
            found = PrintAgentPrincipal(agent_key, warehouse_id)
    if found is None:
        raise HTTPException(status_code=401, detail="打印小程序凭证无效")
    return found
