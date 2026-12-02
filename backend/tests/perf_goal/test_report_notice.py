"""Private media upload and same-report image/link contract, with no network."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.dingtalk.client import DingTalkClient, DingTalkError
from app.perf_goal import report_notice


def test_prepare_uploads_only_image_and_links_to_same_report(monkeypatch):
    board = {"root": {"scope_name": "阿尔法", "period_label": "2026年1月",
                      "metrics": {"gmv": {"achieved": 1200}, "new_sign": {"achieved": 3}}}}
    upload = AsyncMock(return_value="@private-media")
    monkeypatch.setattr("app.perf_goal.report_board.board_for_report", lambda db, report: board)
    captured = []
    monkeypatch.setattr("app.perf_goal.report_image.render_image",
                        lambda value, markdown: captured.append((value, markdown)) or b"png")
    monkeypatch.setattr(report_notice, "get_dingtalk_client", lambda: SimpleNamespace(upload_image=upload))
    result = report_notice.prepare_notice(None, SimpleNamespace(id=27, content_md="原报告"))
    assert captured == [(board, "原报告")]
    upload.assert_awaited_once_with(b"png")
    assert result.media_id == "@private-media"
    assert result.detail_url == "https://leshine.cloud/invoice/perf-goals/reports/27/board"
    assert "1,200美元" in result.summary and "3个" in result.summary


@pytest.mark.parametrize("report_id", [0, -1, True, "../../secret"])
def test_detail_link_rejects_invalid_identity(report_id):
    with pytest.raises(ValueError):
        report_notice.detail_url(report_id)


def test_upload_uses_private_application_media(monkeypatch):
    calls = []
    class HTTP:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, **kwargs):
            calls.append((url, kwargs))
            return httpx.Response(200, json={"errcode": 0, "media_id": "@opaque"},
                                  request=httpx.Request("POST", url))
    monkeypatch.setattr("app.dingtalk.client.httpx.AsyncClient", HTTP)
    client = DingTalkClient()
    client.get_access_token = AsyncMock(return_value="isolated-token")
    assert asyncio.run(client.upload_image(b"png-data")) == "@opaque"
    url, kwargs = calls[0]
    assert url == "https://oapi.dingtalk.com/media/upload"
    assert kwargs["params"] == {"access_token": "isolated-token", "type": "image"}
    assert kwargs["files"] == {"media": ("report.png", b"png-data", "image/png")}


@pytest.mark.parametrize("payload", [{"errcode": 0}, {"errcode": 0, "media_id": ""}, {"errcode": 400}])
def test_upload_requires_confirmed_media_id(monkeypatch, payload):
    class HTTP:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, **kwargs):
            return httpx.Response(200, json=payload, request=httpx.Request("POST", url))
    monkeypatch.setattr("app.dingtalk.client.httpx.AsyncClient", HTTP)
    client = DingTalkClient()
    client.get_access_token = AsyncMock(return_value="isolated-token")
    with pytest.raises(DingTalkError):
        asyncio.run(client.upload_image(b"png-data"))


def test_screenshot_escapes_names_and_historical_content(monkeypatch):
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_css", lambda: "")
    html = report_image.render_html({"root": {"scope_name": '<img src="https://example.com/leak">'},
                                     "notice": "<script>alert(1)</script>"}, "<iframe src='https://example.com'>")
    assert '<img src="https://example.com/leak">' not in html
    assert "<script>alert" not in html and "<iframe" not in html
    assert "&lt;iframe" in html


def test_screenshot_shows_zero_negative_and_over_target_without_fabricating_targets(monkeypatch):
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_css", lambda: "")
    monkeypatch.setattr(report_image, "_logo_src", lambda: "data:image/png;base64,")
    html = report_image.render_html({"root": {"metrics": {
        "gmv": {"achieved": -10, "target": 100, "rate": -.1},
        "new_sign": {"achieved": 0, "target": None, "rate": None},
        "repeat_customers": {"achieved": 8, "target": 5, "rate": 1.6},
        "repeat_amount": {"achieved": 0, "target": 0, "rate": None},
    }}})
    assert "-10<small>美元" in html
    assert "还差 110美元" in html
    assert "160%" in html and '<div class="ring done"' in html and "超出 3个" in html
    assert html.count("未设目标") == 1
    assert "目标 0美元" in html
    assert "width:-" not in html and "nan" not in html.lower()


def test_screenshot_requires_valid_configured_chinese_font(monkeypatch):
    from app.perf_goal import report_image
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "PDF_CJK_FONT_PATH", "/absent/report-font.ttf")
    with pytest.raises(RuntimeError, match="字体不存在"):
        report_image._font_css()


def test_screenshot_adds_attainment_only_to_gmv_and_new_sign(monkeypatch):
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_css", lambda: "")
    html = report_image.render_html({"root": {
        "metrics": {"gmv": {"achieved": 100, "target": 200, "rate": .5}},
        "attainment": {"gmv": {"achieved": 1, "total": 3, "percentage": 33.3},
                       "new_sign": {"achieved": 0, "total": 0, "percentage": None}},
    }})
    assert html.count('class="attainment"') == 2
    assert "达标 1 / 3 人<strong>33.3%</strong>" in html
    assert "--attainment-share:33.33333333%" in html
    assert "暂无可统计人员" in html


def test_screenshot_uses_packaged_logo_and_report_highlight(monkeypatch):
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_css", lambda: "")
    html = report_image.render_html({"root": {
        "period_label": "2026年11月", "scope_name": "公司整体",
        "metrics": {"new_sign": {"achieved": 31, "target": 30, "rate": 31 / 30}},
        "highlight": {"metric": "new_sign", "achieved": 31, "target": 30, "rate": 31 / 30, "gap": 1},
    }})
    assert '<img src="data:image/png;base64,iVBORw' in html and 'alt="LeShine"' in html
    assert '2026年11月业绩战报' in html
    assert '<h2>新签客户超额达标</h2>' in html and '<strong>+1<small>个</small></strong>' in html
    assert 'class="highlight"' not in report_image.render_html({})


def test_screenshot_preserves_missing_values_and_compacts_large_money(monkeypatch):
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_css", lambda: "")
    html = report_image.render_html({"root": {"metrics": {
        "gmv": {"achieved": 1864000, "target": 2000000, "rate": .932},
        "new_sign": {"achieved": None, "target": 40, "rate": None},
    }}})
    assert "186.4<small>万美元" in html and "目标 200万美元" in html
    assert "还差 13.6万美元" in html
    assert "—<small>个" in html and "还差 40个" not in html
    assert 'class="pace' not in html and 'class="ring-pace"' not in html


def test_screenshot_marks_pace_only_while_the_period_is_open(monkeypatch):
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_css", lambda: "")
    root = {"as_of": "2026-11-20", "end": "2026-11-30", "time_progress": .6, "remaining_workdays": 8,
            "metrics": {"gmv": {"achieved": 100, "target": 200, "rate": .5},
                        "new_sign": {"achieved": None, "target": 10, "rate": None},
                        "repeat_customers": {"achieved": 12, "target": 10, "rate": 1.2}}}
    html = report_image.render_html({"root": root})
    assert '<div class="pace behind">比时间进度慢 10.0 个百分点</div>' in html
    assert html.count('class="ring-pace"') == 1  # unknown and completed rings get no tick
    assert "时间进度 60%" in html and "还剩 8 个工作日" in html
    assert '<div class="ring unknown"' in html
    closed = report_image.render_html({"root": {**root, "as_of": "2026-11-30", "time_progress": 1}})
    assert 'class="ring-pace"' not in closed and 'class="pace' not in closed and 'class="time-note"' not in closed
    ahead = report_image.render_html({"root": {**root, "metrics": {"gmv": {"achieved": 140, "target": 200, "rate": .7}}}})
    assert '<div class="pace">比时间进度快 10.0 个百分点</div>' in ahead
    exact = report_image.render_html({"root": {**root, "metrics": {"gmv": {"achieved": 200, "target": 200, "rate": 1}}}})
    assert "刚好达标" in exact and "已提前达成目标" in exact


def test_existing_markdown_and_new_oa_share_receipt_without_extra_messages(monkeypatch):
    from app.dingtalk.work_notify import WorkNotifier
    client = SimpleNamespace(get_access_token=AsyncMock(return_value="isolated"),
                             post=AsyncMock(return_value={"task_id": 42}))
    monkeypatch.setattr("app.dingtalk.work_notify.config.get_dingtalk_settings",
                        lambda: SimpleNamespace(DINGTALK_AGENT_ID="123"))
    monkeypatch.setattr("app.dingtalk.work_notify.get_dingtalk_client", lambda: client)
    notifier = WorkNotifier()
    assert asyncio.run(notifier.send_with_receipt("recipient", "标题", "正文")) == ("accepted", "42")
    client.get_access_token.assert_not_awaited()
    assert client.post.await_count == 1
    assert client.post.call_args.kwargs["json_data"]["msg"] == {
        "msgtype": "markdown", "markdown": {"title": "标题", "text": "正文"}}
    client.post.reset_mock()
    assert asyncio.run(notifier.send_image_notice_with_receipt(
        "recipient", "标题", "@private", "https://leshine.cloud/protected", "关键指标")) == ("accepted", "42")
    assert client.post.await_count == 1
    payload = client.post.call_args.kwargs["json_data"]
    assert payload["userid_list"] == "recipient"
    assert "dept_id_list" not in payload and "to_all_user" not in payload
    assert payload["msg"]["oa"]["body"]["image"] == "@private"
    assert "关键指标" in payload["msg"]["oa"]["body"]["content"]
    assert payload["msg"]["oa"]["message_url"] == payload["msg"]["oa"]["pc_message_url"]
