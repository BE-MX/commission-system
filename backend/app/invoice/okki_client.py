"""OKKI open-platform HTTP boundary: token lifecycle + API calls.

Auth is client_credentials (no OKKI account password, no refresh_token):
POST /v1/oauth2/access_token returns an ~8h Bearer token; we cache it in the
ark_xiaoman_settings row (access_token/token_expires_at) and re-fetch before
expiry. api-sandbox.xiaoman.cn IS the production host (official docs).
Business-level mapping stays in xiaoman_service; this module only talks HTTP.

Convention for future OKKI calls (e.g. order push): always go
ensure_access_token → call → on auth failure retry ONCE with force=True,
exactly as get_order_enums does — the recorded expiry is not authoritative
(server may revoke early), the retry is the self-heal path.
"""

import logging
from datetime import datetime, timedelta
from app.core.time import utc_now_naive

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.invoice import xiaoman_service

logger = logging.getLogger(__name__)

# scope 半角空格分隔（官方鉴权文档 api-3473041）：
# invoices=订单推送；company=客户查询/详情（发票录入页手动同步客户用）。
# OKKI 后台「企业管理 → 外部对接 → API对接」需给应用开通对应模块，否则 401/access_denied
TOKEN_SCOPE = "invoices company"
REQUEST_TIMEOUT = 60  # 官方文档：连接/响应超时均 60s
# 距过期小于该缓冲即视为失效，提前换新，避免推单途中过期
EXPIRY_BUFFER = timedelta(minutes=5)


class OkkiApiError(ValueError):
    """Raised for credential/HTTP failures; message is safe to show admins."""


class OkkiOutcomeUncertainError(OkkiApiError):
    """The request may have been accepted, so automatically retrying could duplicate it."""


class OkkiReadTemporaryError(OkkiApiError):
    """The GET failed in transport or at the server and can be repeated."""


def _base_url() -> str:
    return get_settings().OKKI_API_BASE.rstrip("/")


def fetch_token(*, scope: str = TOKEN_SCOPE) -> tuple[str, datetime]:
    """Fetch a fresh access token via client_credentials.

    Returns (access_token, expires_at_utc).
    """
    settings = get_settings()
    if not settings.OKKI_CLIENT_ID or not settings.OKKI_CLIENT_SECRET:
        raise OkkiApiError("服务器未配置 OKKI_CLIENT_ID / OKKI_CLIENT_SECRET（backend/.env）")
    try:
        resp = httpx.post(
            f"{_base_url()}/v1/oauth2/access_token",
            json={
                "grant_type": "client_credentials",
                "client_id": settings.OKKI_CLIENT_ID,
                "client_secret": settings.OKKI_CLIENT_SECRET,
                "scope": scope,
            },
            timeout=REQUEST_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        logger.warning("OKKI token request failed: %s", exc)
        print(f"[okki_client] token request failed: {exc}", flush=True)
        raise OkkiApiError(f"OKKI 鉴权请求失败：{exc}") from exc

    data = _parse_json(resp, context="鉴权")
    token = data.get("access_token")
    if not token:
        # OAuth 错误体形如 {"error": "invalid_client", "error_description": "..."}
        detail = data.get("error_description") or data.get("error") or resp.text[:200]
        logger.warning("OKKI token response without access_token: %s", detail)
        print(f"[okki_client] token response error: {detail}", flush=True)
        raise OkkiApiError(f"OKKI 鉴权失败：{detail}")

    # 文档称 client_credentials 不返回 expires_in（一般 8 小时），实测返回；两头都兜住
    expires_in = int(data.get("expires_in") or 8 * 3600)
    return token, utc_now_naive() + timedelta(seconds=expires_in)


class FeeReadSession(Session):
    """Private to scheduled fee reads. Never commit a caller's business session."""

    _last_token = None

    def read_token(self, force):
        from app.invoice.models import XiaomanSettings

        row = xiaoman_service.get_settings_row(self)
        key, token, expiry = (row.id, row.access_token, row.token_expires_at) if row else (None, None, None)
        self.rollback()  # End the read snapshot before contacting the provider.
        if (token and expiry and expiry - EXPIRY_BUFFER > utc_now_naive()
                and (not force or token != self._last_token)):
            self._last_token = token
            return token

        fresh, expires = fetch_token()
        with self.begin():
            row = (self.query(XiaomanSettings).order_by(XiaomanSettings.id)
                   .populate_existing().with_for_update().first())
            if row is None and key is None:
                row = XiaomanSettings(id=1, default_currency="USD")
                self.add(row)
            elif row is None or (key is not None and key != row.id):
                raise OkkiApiError("小满配置已变化，请重新核验")
            if (row.access_token, row.token_expires_at) == (token, expiry):
                row.access_token, row.token_expires_at = fresh, expires
            elif (not row.access_token or not row.token_expires_at
                  or row.token_expires_at - EXPIRY_BUFFER <= utc_now_naive()):
                raise OkkiApiError("小满授权已变化，请重新核验")
            winner = row.access_token
        self._last_token = winner
        return winner


def ensure_access_token(db: Session, *, force: bool = False) -> str:
    """Return a valid token, fetching + persisting a new one when needed.

    Caller owns the commit (fetch updates the settings row).
    """
    if isinstance(db, FeeReadSession):
        return db.read_token(force)
    row = xiaoman_service.get_or_create_settings(db)
    if (
        not force
        and row.access_token
        and row.token_expires_at
        and row.token_expires_at - EXPIRY_BUFFER > utc_now_naive()
    ):
        return row.access_token

    token, expires_at = fetch_token()
    row.access_token = token
    row.token_expires_at = expires_at
    return token


def get_order_enums(db: Session) -> dict:
    """GET /v1/invoices/order/orderEnums — enterprise-specific enum lists.

    Retries once with a forced token refresh on auth failure (token may have
    been revoked server-side before its recorded expiry).
    """
    token = ensure_access_token(db)
    data = _get_json("/v1/invoices/order/orderEnums", token, context="订单枚举")
    if data is None:  # auth failure → one forced refresh
        token = ensure_access_token(db, force=True)
        data = _get_json("/v1/invoices/order/orderEnums", token, context="订单枚举")
        if data is None:
            raise OkkiApiError("OKKI 订单枚举拉取失败：token 刷新后仍被拒绝，请检查凭证与 scope")
    return {
        "order_status_list": data.get("order_status_list") or [],
        "currency_list": data.get("currency_list") or [],
        "price_contract_list": data.get("price_contract_list") or [],
    }


def push_order(db: Session, payload: dict, *, before_send=None) -> dict:
    """POST /v1/invoices/order/push — create or edit (payload carries order_id).

    NO SANDBOX: this creates/edits a REAL order in OKKI. Retries once with a
    forced token refresh on auth failure, same as get_order_enums.
    """
    from app.invoice import legacy_sending
    if before_send is None:
        raise ValueError("交易POST必须由当前持久发送执行器提供办理权凭证")
    for force in (False, True):
        token = ensure_access_token(db, force=force)
        db.commit()  # Credential cache only; no policy/invoice locks survive this boundary.
        ticket = before_send()
        data = legacy_sending.invoke(db, ticket, "/v1/invoices/order/push", token, payload, context="订单推送")
        if data is not None:
            return data
    raise OkkiApiError("OKKI 订单推送鉴权被拒绝，请检查凭证与 scope")


def push_outbound(db: Session, payload: dict, *, before_send=None) -> dict:
    """Create one pending outbound; an ambiguous result must never be replayed."""
    from app.invoice import legacy_sending
    if before_send is None:
        raise ValueError("交易POST必须由当前持久发送执行器提供办理权凭证")
    for force in (False, True):
        token = ensure_access_token(db, force=force)
        db.commit()
        ticket = before_send()
        data = legacy_sending.invoke(db, ticket, "/v1/invoices/outbound/push", token, payload, context="分批出库单创建")
        if data is not None:
            if not isinstance(data, dict) or not str(data.get("outbound_invoice_id") or "").isdigit():
                raise OkkiOutcomeUncertainError("小满分批出库响应缺少出库单 ID，请核对原单")
            return data
    raise OkkiApiError("小满分批出库鉴权被拒绝，请检查应用权限")


def query_companies_by_name(db: Session, word: str, *, count: int = 20) -> list[dict]:
    """GET /v1/company/query — 客户查重（search_field=name：公司名/简称模糊）。

    只读接口（company scope），手动同步客户用。
    返回 [{company_id, name, short_name, serial_id, is_public}, ...]。
    """
    params = {"word": word, "search_field": "name", "count": count}
    token = ensure_access_token(db)
    data = _get_json("/v1/company/query", token, context="客户查询", params=params)
    if data is None:  # auth failure → one forced refresh
        token = ensure_access_token(db, force=True)
        data = _get_json("/v1/company/query", token, context="客户查询", params=params)
        if data is None:
            raise OkkiApiError("OKKI 客户查询失败：token 刷新后仍被拒绝，请检查凭证与 scope（客户接口需开通 company 模块）")
    items = (data or {}).get("list") or []
    return items if isinstance(items, list) else []


def get_company_availability(db: Session, company_id: int) -> dict:
    """Read a single selected company; only the exact observed 404 proves absence."""
    for force in (False, True):
        token = ensure_access_token(db, force=force)
        data = _get_json("/v1/company/info", token, context="客户有效性核对",
                         params={"company_id": company_id}, allow_missing=True, timeout=12)
        if data is None:
            continue
        if data is False:
            return {"company_id": str(company_id), "status": "missing"}
        if (not isinstance(data, dict) or str(data.get("company_id")) != str(company_id)
                or not isinstance(data.get("name"), str) or not data["name"].strip()):
            raise OkkiApiError("小满客户身份返回不完整，请稍后重试核对")
        owners = data.get("owner")
        if not isinstance(owners, list):
            raise OkkiApiError("小满客户归属返回不完整，请稍后重试核对")
        return {"company_id": str(company_id), "status": "active", "company_name": data["name"],
                "owner_user_ids": [str(row["user_id"]) for row in owners
                                   if isinstance(row, dict) and row.get("user_id") is not None]}
    raise OkkiApiError("小满客户核对鉴权失败，请稍后重试")


def get_company_info(db: Session, company_id: int) -> dict:
    """GET /v1/company/info — 客户详情（含 owner 跟进人列表）。只读接口（company scope）。"""
    params = {"company_id": company_id}
    token = ensure_access_token(db)
    data = _get_json("/v1/company/info", token, context="客户详情", params=params)
    if data is None:  # auth failure → one forced refresh
        token = ensure_access_token(db, force=True)
        data = _get_json("/v1/company/info", token, context="客户详情", params=params)
        if data is None:
            raise OkkiApiError("OKKI 客户详情拉取失败：token 刷新后仍被拒绝，请检查凭证与 scope（客户接口需开通 company 模块）")
    return data or {}


def get_outbound_info(db: Session, outbound_invoice_id: str) -> dict:
    """Read live outbound handlers for printing; retry only expired authentication."""
    params = {"outbound_invoice_id": outbound_invoice_id}
    token = ensure_access_token(db)
    data = _get_json("/v1/invoices/outbound/info", token, context="出库单详情", params=params)
    if data is None:
        token = ensure_access_token(db, force=True)
        data = _get_json("/v1/invoices/outbound/info", token, context="出库单详情", params=params)
        if data is None:
            raise OkkiApiError("OKKI 出库单详情拉取失败：刷新凭证后仍被拒绝")
    return data or {}


def find_outbound_by_serial(db: Session, serial_id: str) -> dict | None:
    """Only the observed exact 200/code=404 response proves a serial is unused."""
    params = {"serial_id": serial_id}
    for force in (False, True):
        token = ensure_access_token(db, force=force)
        data = _get_json('/v1/invoices/outbound/info', token, context='出库单号查重',
                         params=params, allow_missing=True)
        if data is False:
            return None
        if data is not None:
            if not isinstance(data, dict) or not data.get('outbound_invoice_id') or data.get('serial_id') != serial_id:
                raise OkkiApiError('小满出库单号查重结果无效，停止改号')
            return data
    raise OkkiApiError('小满出库单号查重鉴权失败，停止改号')


def _post_json(path: str, token: str, payload: dict, *, context: str) -> dict | None:
    """POST with Bearer auth. Returns payload data; None means auth failure
    (caller may retry with a fresh token); other failures raise.
    """
    try:
        resp = httpx.post(
            f"{_base_url()}{path}",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
            timeout=REQUEST_TIMEOUT,
        )
    except httpx.TimeoutException as exc:
        # 超时时 OKKI 可能已受理：盲目重试会建出第二张真实订单
        logger.warning("OKKI POST %s timeout: %s", path, exc)
        print(f"[okki_client] POST {path} timeout: {exc}", flush=True)
        raise OkkiOutcomeUncertainError(
            f"OKKI {context}请求超时：订单可能已在 OKKI 生成，请先到 OKKI 后台确认，禁止直接重试"
        ) from exc
    except httpx.HTTPError as exc:
        logger.warning("OKKI POST %s failed: %s", path, exc)
        print(f"[okki_client] POST {path} failed: {exc}", flush=True)
        raise OkkiOutcomeUncertainError(
            f"OKKI {context}请求连接中断：订单可能已被受理，请先到 OKKI 后台确认，禁止直接重试"
        ) from exc

    if resp.status_code == 401:
        return None
    try:
        body = _parse_json(resp, context=context)
    except OkkiApiError as exc:
        raise OkkiOutcomeUncertainError(
            f"OKKI {context}响应无法解析：订单可能已被受理，请先到 OKKI 后台确认，禁止直接重试"
        ) from exc
    if resp.status_code >= 500:
        detail = body.get("message") or resp.text[:500]
        raise OkkiOutcomeUncertainError(
            f"OKKI {context}服务异常（HTTP {resp.status_code}）：{detail}；"
            "订单可能已被受理，请先确认，禁止直接重试"
        )
    if body.get("error") == "access_denied":
        return None
    # 推单成功码保持严格（None/200）：push 是关键路径，未实测过 code=0 形态，不放宽
    if resp.status_code != 200 or (body.get("code") not in (None, 200)):
        detail = body.get("message") or body.get("error_description") or resp.text[:500]
        logger.warning("OKKI POST %s error %s: %s", path, resp.status_code, detail)
        print(f"[okki_client] POST {path} error {resp.status_code}: {detail}", flush=True)
        raise OkkiApiError(f"OKKI {context}失败：{detail}")
    return body.get("data") if isinstance(body.get("data"), dict) else body


def _get_json(
    path: str, token: str, *, context: str, params: dict | None = None,
    timeout: float = REQUEST_TIMEOUT, allow_missing: bool = False,
    client: httpx.Client | None = None, include_envelope: bool = False,
) -> dict | bool | None:
    """GET with Bearer auth. Returns payload data; None means auth failure
    (caller may retry with a fresh token); other failures raise.
    """
    try:
        # params 仅在显式传入时下发：既有测试桩/调用方按 (url, headers, timeout) 签名 mock
        extra = {"params": params} if params is not None else {}
        get = client.get if client is not None else httpx.get
        resp = get(
            f"{_base_url()}{path}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            **extra,
        )
    except httpx.HTTPError as exc:
        logger.warning("OKKI GET %s failed: %s", path, exc)
        print(f"[okki_client] GET {path} failed: {exc}", flush=True)
        error_type = OkkiReadTemporaryError if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)) else OkkiApiError
        raise error_type(f"OKKI {context}请求失败：{exc}") from exc

    if resp.status_code == 401:
        return None
    if resp.status_code == 429 or 500 <= resp.status_code <= 599:
        logger.warning("OKKI GET %s temporary HTTP %s", path, resp.status_code)
        print(f"[okki_client] GET {path} temporary HTTP {resp.status_code}", flush=True)
        raise OkkiReadTemporaryError(f"OKKI {context}暂不可用（HTTP {resp.status_code}）")
    body = _parse_json(resp, context=context)
    if (allow_missing and resp.status_code == 200 and body.get('code') == 404
            and body.get('message') == 'Not Found Resource' and not body.get('data')):
        return False
    if body.get("error") == "access_denied":
        return None
    if resp.status_code != 200 or (body.get("code") not in (None, 0, 200)):
        detail = body.get("message") or body.get("error_description") or resp.text[:200]
        logger.warning("OKKI GET %s error %s: %s", path, resp.status_code, detail)
        print(f"[okki_client] GET {path} error {resp.status_code}: {detail}", flush=True)
        raise OkkiApiError(f"OKKI {context}失败：{detail}")
    return body.get("data") if not include_envelope and isinstance(body.get("data"), dict) else body


def _parse_json(resp: httpx.Response, *, context: str) -> dict:
    try:
        body = resp.json()
    except ValueError as exc:
        logger.warning("OKKI %s non-JSON response (%s): %s", context, resp.status_code, resp.text[:200])
        print(f"[okki_client] {context} non-JSON response {resp.status_code}", flush=True)
        raise OkkiApiError(f"OKKI {context}返回非 JSON（HTTP {resp.status_code}）") from exc
    return body if isinstance(body, dict) else {}
