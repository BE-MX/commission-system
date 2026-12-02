"""钉钉工作通知 — 通过企业内部应用发送消息给指定用户"""

import logging

import httpx

from app.dingtalk import config
from app.dingtalk.client import get_dingtalk_client, DingTalkError

logger = logging.getLogger("commission.dingtalk")


def worknotice_configured(settings=None) -> bool:
    settings = settings or config.get_dingtalk_settings()
    return all((settings.DINGTALK_APP_KEY, settings.DINGTALK_APP_SECRET, settings.DINGTALK_AGENT_ID))


class WorkNotifier:
    """企业内部应用工作通知（发给指定用户）"""

    async def send_with_receipt(self, user_id: str, title: str, markdown_text: str,
                                *, retry_definite_failures: bool = False) -> tuple[str, str | None]:
        """One attempt; distinguish explicit rejection from uncertain delivery."""
        return await self._send_message_with_receipt(user_id, {
            "msgtype": "markdown", "markdown": {"title": title, "text": markdown_text},
        }, retry_definite_failures=retry_definite_failures)

    async def send_image_notice_with_receipt(self, user_id: str, title: str,
                                             media_id: str, detail_url: str,
                                             summary: str = "") -> tuple[str, str | None]:
        """One OA work notice, with a private application image and protected detail link.

        DingTalk message-types-and-data-format documents oa.body.image as @mediaId.
        No public image URL or second notification is needed.
        """
        return await self._send_message_with_receipt(user_id, {
            "msgtype": "oa",
            "oa": {
                "message_url": detail_url, "pc_message_url": detail_url,
                "head": {"text": "绩效战报", "bgcolor": "FFD4941C"},
                "body": {"title": title, "image": media_id,
                         "content": (summary[:400] + "\n点击查看完整看板与分析").strip()},
            },
        }, retry_definite_failures=True)

    async def _send_message_with_receipt(self, user_id: str, message: dict,
                                         *, retry_definite_failures: bool = False) -> tuple[str, str | None]:
        agent_id = config.get_dingtalk_settings().DINGTALK_AGENT_ID
        if not agent_id or not user_id:
            return "unconfigured", None
        client = get_dingtalk_client()
        if retry_definite_failures:
            try:
                # No message request has started. Any token failure is safe to retry.
                await client.get_access_token()
            except Exception as exc:
                logger.warning("work notification token unavailable: %s", type(exc).__name__)
                print(f"[DINGTALK] work notification token unavailable: {type(exc).__name__}", flush=True)
                return "rejected", None
        try:
            receipt = await client.post("topapi/message/corpconversation/asyncsend_v2", json_data={
                "agent_id": agent_id, "userid_list": user_id,
                "msg": message,
            })
            if "task_id" not in receipt:
                return "unknown", None
            return "accepted", str(receipt["task_id"])
        except DingTalkError as exc:
            if str(exc.code) in {"130101", "-1"} and str(exc.message or "").strip() == "系统繁忙":
                logger.warning("work notification outcome unknown code=%s", exc.code)
                print(f"[DINGTALK] work notification outcome unknown code={exc.code}", flush=True)
                return "unknown", None
            logger.warning("work notification rejected code=%s", exc.code)
            print(f"[DINGTALK] work notification rejected code={exc.code}", flush=True)
            return "rejected", None
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            if retry_definite_failures:
                logger.warning("work notification connection failed: %s", type(exc).__name__)
                print(f"[DINGTALK] work notification connection failed: {type(exc).__name__}", flush=True)
                return "rejected", None
            logger.warning("work notification outcome unknown: %s", type(exc).__name__)
            print(f"[DINGTALK] work notification outcome unknown: {type(exc).__name__}", flush=True)
            return "unknown", None
        except Exception as exc:
            logger.warning("work notification outcome unknown: %s", type(exc).__name__)
            print(f"[DINGTALK] work notification outcome unknown: {type(exc).__name__}", flush=True)
            return "unknown", None

    async def send_to_users(
        self,
        user_ids: list[str],
        title: str,
        markdown_text: str,
    ):
        """
        向指定用户发送工作通知（Markdown）。
        user_ids: 钉钉 UserID 列表
        """
        client = get_dingtalk_client()
        settings_client = client  # get agent_id from settings
        from app.dingtalk.config import get_dingtalk_settings
        agent_id = get_dingtalk_settings().DINGTALK_AGENT_ID

        if not agent_id:
            logger.warning("DINGTALK_AGENT_ID 未配置，跳过工作通知")
            print("[DINGTALK] DINGTALK_AGENT_ID 未配置，跳过工作通知", flush=True)
            return False

        try:
            await client.post("topapi/message/corpconversation/asyncsend_v2", json_data={
                "agent_id": agent_id,
                "userid_list": ",".join(user_ids),
                "msg": {
                    "msgtype": "markdown",
                    "markdown": {
                        "title": title,
                        "text": markdown_text,
                    },
                },
            })
            logger.info("工作通知已发送给 %s", user_ids)
            return True
        except DingTalkError as e:
            logger.error("工作通知发送失败: %s", e)
            print(f"[DINGTALK] 工作通知发送失败: {e}", flush=True)
            return False

    async def send_oa_notice(
        self,
        user_ids: list[str],
        title: str,
        content: str,
        message_url: str = "",
    ):
        """
        发送 OA 消息通知（带详情链接）。
        """
        client = get_dingtalk_client()
        from app.dingtalk.config import get_dingtalk_settings
        agent_id = get_dingtalk_settings().DINGTALK_AGENT_ID

        if not agent_id:
            logger.warning("DINGTALK_AGENT_ID 未配置，跳过工作通知")
            print("[DINGTALK] DINGTALK_AGENT_ID 未配置，跳过工作通知", flush=True)
            return False

        try:
            await client.post("topapi/message/corpconversation/asyncsend_v2", json_data={
                "agent_id": agent_id,
                "userid_list": ",".join(user_ids),
                "msg": {
                    "msgtype": "oa",
                    "oa": {
                        "message_url": message_url,
                        "head": {
                            "bgcolor": "FFBBBBBB",
                            "text": title,
                        },
                        "body": {
                            "content": content,
                        },
                    },
                },
            })
            return True
        except DingTalkError as e:
            logger.error("OA 通知发送失败: %s", e)
            print(f"[DINGTALK] OA 通知发送失败: {e}", flush=True)
            return False


_notifier: WorkNotifier | None = None


def get_work_notifier() -> WorkNotifier:
    global _notifier
    if _notifier is None:
        _notifier = WorkNotifier()
    return _notifier
