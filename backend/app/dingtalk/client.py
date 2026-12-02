"""钉钉 API 客户端 — token 管理、签名、请求封装"""

import time
import hmac
import hashlib
import base64
import urllib.parse
import logging

import httpx

from app.dingtalk.config import get_dingtalk_settings

logger = logging.getLogger("commission.dingtalk")


class DingTalkError(Exception):
    """钉钉 API 调用异常"""

    def __init__(self, code: int, message: str):
        self.code = code
        self.message = message
        super().__init__(f"DingTalkError({code}): {message}")


class DingTalkClient:
    """钉钉企业内部应用 API 客户端"""

    BASE_URL = "https://oapi.dingtalk.com"

    def __init__(self):
        settings = get_dingtalk_settings()
        self.app_key = settings.DINGTALK_APP_KEY
        self.app_secret = settings.DINGTALK_APP_SECRET
        self._token: str | None = None
        self._token_expires: float = 0

    async def get_access_token(self) -> str:
        """获取 access_token（自动缓存，过期前 60 秒刷新）"""
        if self._token and time.time() < self._token_expires - 60:
            return self._token

        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{self.BASE_URL}/gettoken",
                params={"appkey": self.app_key, "appsecret": self.app_secret},
                timeout=10,
            )
            data = resp.json()
            if data.get("errcode") != 0:
                raise DingTalkError(data.get("errcode", -1), data.get("errmsg", "获取token失败"))

            self._token = data["access_token"]
            self._token_expires = time.time() + data.get("expires_in", 7200)
            logger.info("DingTalk access_token refreshed, expires in %ds", data.get("expires_in", 7200))
            return self._token

    async def post(self, endpoint: str, params: dict | None = None, json_data: dict | None = None) -> dict:
        """带 token 的 POST 请求"""
        token = await self.get_access_token()
        url = f"{self.BASE_URL}/{endpoint}"
        query = {"access_token": token}
        if params:
            query.update(params)

        async with httpx.AsyncClient() as client:
            resp = await client.post(url, params=query, json=json_data, timeout=15)
            data = resp.json()
            if data.get("errcode", 0) != 0:
                raise DingTalkError(data.get("errcode", -1), data.get("errmsg", "unknown"))
            return data

    async def upload_image(self, content: bytes) -> str:
        """Upload an application image; never expose token-bearing URLs to recipients."""
        if not content or len(content) > 10 * 1024 * 1024:
            raise ValueError("钉钉图片为空或超过 10MB")
        token = await self.get_access_token()
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.BASE_URL}/media/upload",
                params={"access_token": token, "type": "image"},
                files={"media": ("report.png", content, "image/png")}, timeout=30,
            )
            response.raise_for_status()
            data = response.json()
        media_id = data.get("media_id")
        if data.get("errcode") != 0 or not isinstance(media_id, str) or not media_id.strip():
            raise DingTalkError(data.get("errcode", -1), "图片上传未确认")
        return media_id

    async def get(self, endpoint: str, params: dict | None = None) -> dict:
        """带 token 的 GET 请求"""
        token = await self.get_access_token()
        url = f"{self.BASE_URL}/{endpoint}"
        query = {"access_token": token}
        if params:
            query.update(params)

        async with httpx.AsyncClient() as client:
            resp = await client.get(url, params=query, timeout=15)
            data = resp.json()
            if data.get("errcode", 0) != 0:
                raise DingTalkError(data.get("errcode", -1), data.get("errmsg", "unknown"))
            return data

    async def get_userid_by_mobile(self, mobile: str) -> str | None:
        """通过手机号查询钉钉 userId，找不到返回 None，API 异常向上抛出"""
        data = await self.post(
            "topapi/v2/user/getbymobile",
            json_data={"mobile": mobile},
        )
        return data.get("result", {}).get("userid")

    @staticmethod
    def sign_webhook(timestamp_ms: str, secret: str) -> str:
        """计算 Webhook 签名"""
        string_to_sign = f"{timestamp_ms}\n{secret}"
        hmac_code = hmac.new(
            secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            digestmod=hashlib.sha256,
        ).digest()
        return urllib.parse.quote_plus(base64.b64encode(hmac_code).decode())


# 全局单例
_client: DingTalkClient | None = None


def get_dingtalk_client() -> DingTalkClient:
    global _client
    if _client is None:
        _client = DingTalkClient()
    return _client
