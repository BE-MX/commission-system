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
    html = report_image.render_html({"root": {"as_of": "2026-11-30", "end": "2026-11-30", "metrics": {
        "gmv": {"achieved": -10, "target": 100, "rate": -.1},
        "new_sign": {"achieved": 0, "target": None, "rate": None},
        "repeat_customers": {"achieved": 8, "target": 5, "rate": 1.6},
        "repeat_amount": {"achieved": 0, "target": 0, "rate": None},
    }}})
    assert "-10<small>美元" in html and "目标 100美元" in html
    assert '<section class="metric red" data-metric="gmv">' in html and "--share:0.0000" in html
    assert '<section class="metric none" data-metric="new_sign">' in html and html.count("未设目标") == 1
    assert '<section class="metric green" data-metric="repeat_customers">' in html and "160%" in html
    assert "复购金额" not in html and "GMV" not in html
    assert "--share:-" not in html and "nan" not in html.lower()


def test_screenshot_requires_valid_configured_chinese_font(monkeypatch):
    from app.perf_goal import report_image
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "PDF_CJK_FONT_PATH", "/absent/report-font.ttf")
    with pytest.raises(RuntimeError, match="字体不存在"):
        report_image._font_css()


def test_screenshot_uses_packaged_logo_and_keeps_highlight_in_details(monkeypatch):
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_css", lambda: "")
    html = report_image.render_html({"root": {
        "period_label": "2026年11月", "scope_name": "公司整体",
        "metrics": {"new_sign": {"achieved": 31, "target": 30, "rate": 31 / 30}},
        "highlight": {"metric": "new_sign", "achieved": 31, "target": 30, "rate": 31 / 30, "gap": 1},
    }})
    assert '<img src="data:image/png;base64,iVBORw' in html and 'alt="LeShine"' in html
    assert '2026年11月业绩战报' in html
    assert 'data-metric="new_sign"' in html and 'class="highlight"' not in html
    assert 'class="highlight"' not in report_image.render_html({})


def test_screenshot_preserves_missing_values_and_compacts_large_money(monkeypatch):
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_css", lambda: "")
    html = report_image.render_html({"root": {"metrics": {
        "gmv": {"achieved": 1864000, "target": 2000000, "rate": .932},
        "new_sign": {"achieved": None, "target": 40, "rate": None},
        "repeat_customers": {"achieved": 3, "target": 4, "rate": .75},
    }}})
    assert "186.4<small>万美元" in html and "目标 200万美元" in html
    assert "—<small></small>" in html and '<section class="metric none" data-metric="new_sign">' in html
    big = report_image.render_html({"root": {"metrics": {"gmv": {"achieved": 132050000, "target": 1, "rate": 1}}}})
    assert "13,205<small>万美元" in big


def test_screenshot_judges_open_months_by_elapsed_time_and_leads_with_alerts(monkeypatch):
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_css", lambda: "")
    root = {"as_of": "2026-11-20", "end": "2026-11-30", "time_progress": .6, "month": 11, "scope_name": "张三",
            "metrics": {"gmv": {"achieved": 100, "target": 200, "rate": .5},
                        "new_sign": {"achieved": 1, "target": 10, "rate": .1},
                        "repeat_customers": {"achieved": 12, "target": 10, "rate": 1.2}}}
    html = report_image.render_html({"root": root})
    assert '<section class="metric amber" data-metric="gmv">' in html  # 50% done at 60% of the month
    assert '<section class="metric red" data-metric="new_sign">' in html
    assert "截至 11月20日" in html and "有指标完成不到 80%" in html
    closed = report_image.render_html({"root": {**root, "as_of": "2026-11-30", "time_progress": 1}})
    assert '<section class="metric red" data-metric="gmv">' in closed and "张三 · 全月" in closed
    alerted = report_image.render_html({"root": {**root, "progress": {"months": [], "alerts": [
        {"level": "red", "text": "新签客户已连续 2 个月没完成目标"}, {"level": "amber", "text": "x"}]}}})
    assert "新签客户已连续 2 个月没完成目标，另有 1 项提醒" in alerted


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


def test_screenshot_font_falls_back_locally_after_embedded_decode_failure(monkeypatch):
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_data", lambda path: "embedded")
    css = report_image._font_css()
    assert "src:url(data:font/ttf;base64,embedded),local('Noto Sans CJK SC')" in css
    assert "https:" not in css


def test_oa_canvas_fits_three_metrics_at_phone_size(monkeypatch):
    import struct
    from playwright.sync_api import sync_playwright
    from app.perf_goal import report_image
    monkeypatch.setattr(report_image, "_font_css", lambda: "")
    board = {"root": {"period_label": "2026年11月", "month": 11, "scope_name": "公司整体",
                      "as_of": "2026-11-30", "end": "2026-11-30", "metrics": {
                          "gmv": {"achieved": 13205000, "target": 15000000, "rate": .8803},
                          "new_sign": {"achieved": 31, "target": 30, "rate": 31 / 30},
                          "repeat_customers": {"achieved": 54, "target": 100, "rate": .54},
                          "repeat_amount": {"achieved": 1234567, "target": 2000000, "rate": .617},
                      }, "progress": {"months": [], "alerts": [
                          {"level": "red", "text": "复购客户本月只完成 54%，低于 80%"}]}}}
    html = report_image.render_html(board)
    visible = html.split("</style>", 1)[1].split('alt="LeShine"', 1)[1]
    assert "GMV" not in visible and "复购金额" not in visible
    with sync_playwright() as playwright:
        browser = report_image._launch_chromium(playwright)
        try:
            page = browser.new_page(viewport={"width": 360, "height": 180}, device_scale_factor=3)
            page.route("**/*", lambda route: route.abort())
            page.set_content(html)
            page.evaluate("async () => { await document.fonts.ready; await document.querySelector('img').decode(); }")
            assert page.locator("main").bounding_box() == {"x": 0, "y": 0, "width": 360, "height": 180}
            assert page.locator(".metric").count() == 3
            assert page.locator(".metric.red").count() == 1 and page.locator(".metric.green").count() == 1
            assert "复购客户本月只完成 54%" in page.locator(".headline").inner_text()
            assert page.evaluate("""() => [...document.querySelectorAll('.metric, .amount, .metric p, .rate, .headline')].every(el => {
                const box = el.getBoundingClientRect();
                return box.x >= 0 && box.y >= 0 && box.right <= 360 && box.bottom <= 180
                    && el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1;
            })""")
            # Nothing smaller than 10 CSS px: about 10pt once DingTalk scales the 2:1 thumbnail to a phone.
            assert page.evaluate("""() => Math.min(...[...document.querySelectorAll('main *')]
                .filter(el => el.childNodes.length && [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()))
                .map(el => parseFloat(getComputedStyle(el).fontSize)))""") >= 10
            png = page.locator("main").screenshot(type="png")
            assert struct.unpack(">II", png[16:24]) == (1080, 540)
        finally:
            browser.close()
