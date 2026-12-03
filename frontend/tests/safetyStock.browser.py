"""Run against the isolated safety-stock Vite fixture (Playwright + Chrome).

npm --prefix frontend run dev -- --config tests/fixtures/safety-stock/vite.config.js --host 127.0.0.1 --port 3768
python frontend/tests/safetyStock.browser.py [screenshot-directory]
"""
import re
import sys
from os import environ
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ORIGIN = f"http://127.0.0.1:{environ.get('SAFETY_STOCK_TEST_PORT', '3768')}"
FIXTURE = f"{ORIGIN}/tests/fixtures/safety-stock/"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else None


def screenshot(page, name):
    if OUT is not None:
        OUT.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=OUT / f"after-{name}.png", animations="disabled")


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def open_page(page, path):
    page.goto(f"{FIXTURE}#/stock/{path}")
    if path == "safety-config":
        expect(page).to_have_title("安全库存设置")
        expect(model(page, "SKU-01")).to_be_visible(timeout=30000)
    else:
        expect(page).to_have_title("安全库存日报")
        expect(page.get_by_text("紧缺 SKU 列表")).to_be_visible(timeout=30000)


def model(page, name):
    return page.locator(".safety-panel .el-table").get_by_text(name, exact=True)


def stock(page, index=0):
    return page.locator(".editable-cell input").nth(index)


def edit(page, value, index=0):
    stock(page, index).fill(str(value))
    stock(page, index).press("Tab")
    expect(stock(page, index)).to_have_value(str(value))


def calls(page, url, method="post"):
    return page.evaluate(
        "([url, method]) => safetyFixture.calls.filter(call => call.url === url && call.method === method)",
        [url, method],
    )


def choose_alternate_date(page):
    alternate = page.evaluate("safetyFixture.alternateDate")
    date_input = page.get_by_placeholder("选择日期")
    date_input.fill(alternate)
    date_input.press("Enter")
    expect(page.get_by_text("筛选条件已修改，查询后生效。")).to_be_visible()
    return alternate


def select_page_size(page, size):
    page.locator(".el-pagination__sizes .el-select").click()
    page.get_by_role("option", name=f"{size}条/页").click()


def submit_cart_order(page):
    button(page, "购物车").click()
    item = page.locator(".cart-drawer").get_by_role("row").filter(has_text="SKU-01")
    item.locator(".el-checkbox").click()
    button(page, "生成生产订单").click()
    page.get_by_placeholder("请输入批次号").fill("TEST-PRODUCTION-01")
    button(page, "提交").click()
    expect(page.get_by_text("生产订单创建成功")).to_be_visible()


def test_dirty_navigation(page):
    open_page(page, "safety-config")
    edit(page, 42)
    page.locator(".el-pager li").get_by_text("2", exact=True).click()
    expect(page.get_by_text("安全库存尚未保存", exact=True)).to_be_visible()
    screenshot(page, "01-unsaved-paging")
    page.keyboard.press("Escape")
    expect(stock(page)).to_have_value("42")
    expect(page.locator(".el-pager .is-active")).to_have_text("1")

    page.get_by_placeholder("搜索产品名或型号").fill("SKU-01")
    button(page, "查询").click()
    expect(page.get_by_text("安全库存尚未保存", exact=True)).to_be_visible()
    button(page, "保存并继续").click()
    expect(page.locator(".editable-cell input")).to_have_count(1)
    expect(stock(page)).to_have_value("42")
    assert len(calls(page, "/safety")) == 1
    assert page.evaluate("window.dispatchEvent(new Event('beforeunload', { cancelable: true }))")

    edit(page, 43)
    button(page, "刷新").click()
    button(page, "放弃修改").click()
    expect(stock(page)).to_have_value("42")
    edit(page, 44)
    button(page, "重置").click()
    button(page, "放弃修改").click()
    expect(model(page, "SKU-02")).to_be_visible()

    edit(page, 45)
    model_header = page.locator(".safety-panel .el-table__header th").filter(has_text="型号")
    model_header.locator(".caret-wrapper").click()
    expect(page.get_by_text("安全库存尚未保存", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(model_header.locator(".caret-wrapper")).not_to_have_class(re.compile(r"\bascending\b"))
    expect(stock(page)).to_have_value("45")

    # Chromium shows a native stay/leave dialog on whole-document reload.
    stock(page).fill("47")
    seen = []
    def stay(dialog):
        seen.append(dialog.type)
        dialog.dismiss()
    page.on("dialog", stay)
    page.evaluate("setTimeout(() => window.location.reload(), 0)")
    page.wait_for_function("document.querySelector('.editable-cell input')?.value === '47'")
    # A browser round trip dispatches the pending native dialog to the handler.
    page.wait_for_function("!window.dispatchEvent(new Event('beforeunload', { cancelable: true }))")
    assert seen == ["beforeunload"]
    expect(stock(page)).to_have_value("47")
    page.remove_listener("dialog", stay)

    page.get_by_role("link", name="安全库存日报", exact=True).click()
    expect(page.get_by_text("安全库存尚未保存", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(page).to_have_title("安全库存设置")
    page.get_by_role("link", name="安全库存日报", exact=True).click()
    button(page, "放弃修改").click()
    expect(page.get_by_text("紧缺 SKU 列表")).to_be_visible()
    page.get_by_role("link", name="安全库存设置", exact=True).click()
    expect(stock(page)).to_have_value("42")
    edit(page, 46)
    page.locator(".el-pager li").get_by_text("2", exact=True).click()
    button(page, "放弃修改").click()
    expect(model(page, "SKU-21")).to_be_visible()

    edit(page, 70)
    select_page_size(page, 50)
    expect(page.get_by_text("安全库存尚未保存", exact=True)).to_be_visible()
    button(page, "放弃修改").click()
    expect(model(page, "SKU-25")).to_be_visible()
    expect(page.locator(".editable-cell input")).to_have_count(25)


def test_page_size_reverts_on_close(page):
    open_page(page, "safety-config")
    edit(page, 42)
    select_page_size(page, 50)
    expect(page.get_by_text("安全库存尚未保存", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".el-pagination__sizes")).to_contain_text("20条/页")
    expect(page.locator(".editable-cell input")).to_have_count(20)
    expect(stock(page)).to_have_value("42")
    screenshot(page, "09-page-size-restored")

    select_page_size(page, 50)
    button(page, "放弃修改").click()
    expect(page.locator(".el-pagination__sizes")).to_contain_text("50条/页")
    expect(page.locator(".editable-cell input")).to_have_count(25)


def test_cart_order_preserves_unsaved_threshold(page):
    open_page(page, "safety-config")
    edit(page, 42)
    reads = len(calls(page, "/safety", "get"))
    submit_cart_order(page)
    expect(page.locator(".el-message--info")).to_contain_text("未保存的安全库存修改已保留")
    assert len(calls(page, "/production/orders")) == 1
    assert len(calls(page, "/safety", "get")) == reads
    expect(page.locator(".cart-drawer")).to_contain_text("购物车为空")
    page.locator(".el-drawer__close-btn").click()
    expect(stock(page)).to_have_value("42")
    screenshot(page, "10-cart-order-retains-draft")

    button(page, "保存所有").click()
    expect(page.get_by_text("未保存", exact=True)).to_have_count(0)
    expect(model(page, "SKU-01").locator("xpath=ancestor::tr").locator(".in-transit-value")).to_have_text("8")


def test_conflict_requires_refresh_before_editing_again(page):
    open_page(page, "safety-config")
    page.evaluate("safetyFixture.simulateThresholdChange()")
    edit(page, 42)
    button(page, "保存所有").click()
    reason = page.get_by_text("安全库存配置已变化，请刷新列表后重新填写，再保存。", exact=False)
    expect(reason).to_be_visible()
    screenshot(page, "12-conflict-refresh-and-reenter")

    edit(page, 43)
    expect(reason).to_have_count(0)
    button(page, "保存所有").click()
    expect(reason).to_be_visible()
    assert [call["body"]["items"][0]["expected_version"] for call in calls(page, "/safety")] == [3, 3]

    button(page, "刷新").click()
    button(page, "放弃修改").click()
    expect(stock(page)).to_have_value("33")
    edit(page, 44)
    button(page, "保存所有").click()
    expect(page.get_by_text("未保存", exact=True)).to_have_count(0)
    assert calls(page, "/safety")[2]["body"]["items"][0]["expected_version"] == 4


def test_preview_and_partial_save(page):
    open_page(page, "safety-config")
    edit(page, 56)
    button(page, "AI 批量生成").click()
    expect(stock(page)).to_have_value("70")
    edit(page, 60, 1)  # Manual edits made after generating are independent.
    button(page, "清除预览").click()
    expect(stock(page)).to_have_value("10")
    expect(stock(page, 1)).to_have_value("60")
    expect(page.get_by_text("未保存", exact=True)).to_have_count(1)
    screenshot(page, "07-cleared-preview")
    button(page, "保存所有").click()
    expect(page.get_by_text("保存 1 条安全库存配置成功")).to_be_visible()
    assert [item["product_id"] for item in calls(page, "/safety")[0]["body"]["items"]] == [102]

    row = page.locator(".el-table__body tr").filter(has_text="SKU-01")
    row.get_by_role("button", name="AI", exact=True).click()
    button(page, "应用建议").click()
    expect(stock(page)).to_have_value("70")
    button(page, "清除预览").click()
    expect(stock(page)).to_have_value("10")
    expect(page.get_by_text("未保存", exact=True)).to_have_count(0)

    edit(page, 51)
    edit(page, 61, 1)
    page.evaluate("safetyFixture.failIds = [102]")
    button(page, "刷新").click()
    button(page, "保存并继续").click()
    expect(page.get_by_text("SKU-02（102）SKU 不存在或已停用，请刷新")).to_be_visible()
    expect(page.get_by_text("未保存", exact=True)).to_have_count(1)
    expect(stock(page)).to_have_value("51")
    expect(stock(page, 1)).to_have_value("61")
    assert calls(page, "/safety")[1]["body"]["items"][0]["expected_version"] == 3
    screenshot(page, "02-partial-save")
    page.evaluate("safetyFixture.failIds = []")
    button(page, "保存所有").click()
    expect(page.get_by_text("未保存", exact=True)).to_have_count(0)
    assert [item["product_id"] for item in calls(page, "/safety")[2]["body"]["items"]] == [102]
    edit(page, 52)
    button(page, "保存所有").click()
    expect(page.get_by_text("未保存", exact=True)).to_have_count(0)
    assert calls(page, "/safety")[3]["body"]["items"][0]["expected_version"] == 4


def test_late_ai_in_cached_tab(page):
    open_page(page, "safety-config")
    button(page, "AI 批量生成").evaluate("(button) => { safetyFixture.aiDelay = 1500; button.click() }")
    page.get_by_role("link", name="安全库存日报", exact=True).click()
    expect(page.get_by_text("紧缺 SKU 列表")).to_be_visible()
    page.get_by_role("link", name="安全库存设置", exact=True).click()
    expect(button(page, "AI 批量生成")).to_be_enabled()
    expect(stock(page)).to_have_value("10")
    expect(page.get_by_text("未保存", exact=True)).to_have_count(0)


def test_sku_parameters_follow_adopted_ai_and_survive_manual_edits(page):
    page.set_viewport_size({"width": 1600, "height": 1000})
    open_page(page, "safety-config")
    expect(page.get_by_text("采纳 AI 建议时，保存该行阈值和试算参数。手动改阈值时，保留原有参数。")).to_be_visible()
    for label in ("备货周期", "安全系数"):
        header = page.get_by_role("columnheader", name=label, exact=True)
        expect(header).to_be_visible()
        assert header.locator(".cell").evaluate("(cell) => cell.scrollWidth <= cell.clientWidth")
    first, second, third = [page.locator(".el-table__body tr").filter(has_text=f"SKU-0{index}") for index in (1, 2, 3)]

    def expect_saved_parameters():
        for row, days, factor in ((first, "45 天", "2 倍"), (second, "46 天", "2.25 倍")):
            expect(row.get_by_text(days, exact=True)).to_be_visible()
            expect(row.get_by_text(factor, exact=True)).to_be_visible()

    expect_saved_parameters()
    expect(third.get_by_text("未设置", exact=True)).to_have_count(2)
    def set_trial_value(label, value):
        field = page.get_by_role("spinbutton", name=label, exact=True)
        field.fill(value)
        field.press("Tab")
        expect(field).to_have_value(value)

    set_trial_value("试算备货周期", "18")
    set_trial_value("试算安全系数", "2.25")
    for index, value in enumerate((51, 52, 53)):
        edit(page, value, index)
    button(page, "保存所有").click()
    expect(page.get_by_text("保存 3 条安全库存配置成功")).to_be_visible()
    expect(third.get_by_text("30 天", exact=True)).to_be_visible()
    expect(third.get_by_text("1.5 倍", exact=True)).to_be_visible()
    expect_saved_parameters()
    manual_payload = calls(page, "/safety")[0]["body"]
    assert set(manual_payload) == {"items"}
    assert [item["safety_stock"] for item in manual_payload["items"]] == [51, 52, 53]
    assert all("ai_trial" not in item for item in manual_payload["items"])

    first.get_by_role("button", name="AI", exact=True).click()
    expect(page.get_by_text("本次试算参数 18 天，2.25 倍", exact=True)).to_be_visible()
    button(page, "应用建议").click()
    expect(stock(page)).to_have_value("70")
    expect(first.get_by_text("18 天", exact=True)).to_be_visible()
    set_trial_value("试算备货周期", "75")
    set_trial_value("试算安全系数", "3.25")
    button(page, "保存所有").click()
    expect(page.get_by_text("保存 1 条安全库存配置成功")).to_be_visible()
    expect(first.get_by_text("18 天", exact=True)).to_be_visible()
    expect(first.get_by_text("2.25 倍", exact=True)).to_be_visible()
    expect(page.get_by_text("未保存", exact=True)).to_have_count(0)
    trial_payload = calls(page, "/safety")[1]["body"]["items"][0]["ai_trial"]
    assert trial_payload == {"lead_time_days": 18, "safety_factor": 2.25, "source": "formula"}
    screenshot(page, "14-accepted-ai-trial")

    page.get_by_placeholder("搜索产品名或型号").fill("SKU-0")
    button(page, "查询").click()
    expect(page.locator(".editable-cell input")).to_have_count(9)
    button(page, "AI 批量生成").click()
    expect(first.get_by_text("75 天", exact=True)).to_be_visible()
    edit(page, 54, 1)
    expect(second.get_by_text("46 天", exact=True)).to_be_visible()
    button(page, "保存所有").click()
    expect(page.get_by_text("保存 9 条安全库存配置成功")).to_be_visible()
    mixed = calls(page, "/safety")[2]["body"]["items"]
    assert mixed[0]["ai_trial"] == {"lead_time_days": 75, "safety_factor": 3.25, "source": "formula"}
    assert mixed[1]["safety_stock"] == 54 and "ai_trial" not in mixed[1]
    expect(second.get_by_text("2.25 倍", exact=True)).to_be_visible()

    set_trial_value("试算备货周期", "28")
    button(page, "AI 批量生成").click()
    expect(first.get_by_text("28 天", exact=True)).to_be_visible()
    button(page, "清除预览").click()
    expect(first.get_by_text("75 天", exact=True)).to_be_visible()
    expect(page.get_by_text("未保存", exact=True)).to_have_count(0)
    button(page, "保存所有").click()
    expect(page.get_by_text("没有需要保存的更改")).to_be_visible()
    assert len(calls(page, "/safety")) == 3

    suggestions = calls(page, "/safety/auto-generate")
    assert [(call["body"]["lead_time_days"], call["body"]["safety_factor"]) for call in suggestions] == [
        (18, 2.25), (75, 3.25), (28, 3.25),
    ]


def test_push(page):
    open_page(page, "daily-report")
    today = page.evaluate("safetyFixture.today")
    alternate = choose_alternate_date(page)
    expect(page.get_by_text(f"日报日期 {today}", exact=False)).to_be_visible()
    button(page, "推送钉钉").click()
    expect(page.get_by_text(f"确定推送钉钉「{today} 的安全库存日报」", exact=False)).to_be_visible()
    assert not calls(page, "/daily-report/push")
    screenshot(page, "03-confirm-push")
    button(page, "取消").click()
    expect(button(page, "推送钉钉")).to_be_enabled()
    assert not calls(page, "/daily-report/push")

    button(page, "推送钉钉").click()
    button(page, "确定推送钉钉").click()
    expect(page.get_by_text("已发送", exact=True)).to_be_visible()
    assert [call["params"]["report_date"] for call in calls(page, "/daily-report/push")] == [today]
    expect(page.get_by_placeholder("选择日期")).to_have_value(alternate)
    button(page, "推送钉钉").click()
    expect(page.locator(".el-message--info")).to_contain_text(f"{today} 的日报已推送钉钉。")
    assert len(calls(page, "/daily-report/push")) == 1
    screenshot(page, "11-duplicate-push-info")


def test_push_stale_status(page):
    open_page(page, "daily-report")
    page.evaluate("safetyFixture.sentByScheduler = true")
    today = page.evaluate("safetyFixture.today")
    button(page, "推送钉钉").click()
    button(page, "确定推送钉钉").click()
    expect(page.locator(".el-message--info")).to_contain_text(f"{today} 的日报已推送钉钉。")
    expect(page.get_by_text("已发送", exact=True)).to_be_visible()


def test_push_failure_remains_retryable(page):
    open_page(page, "daily-report")
    page.evaluate("safetyFixture.rejectPush = true")
    button(page, "推送钉钉").click()
    button(page, "确定推送钉钉").click()
    expect(page.locator(".el-message--error")).to_contain_text("未获钉钉确认，请核对通知配置和接收人后重试。")
    expect(page.get_by_text("未发送", exact=True)).to_be_visible()
    expect(button(page, "推送钉钉")).to_be_enabled()
    screenshot(page, "13-push-failure-unmarked")

    page.evaluate("safetyFixture.rejectPush = false")
    button(page, "推送钉钉").click()
    button(page, "确定推送钉钉").click()
    expect(page.get_by_text("已发送", exact=True)).to_be_visible()
    assert len(calls(page, "/daily-report/push")) == 2


def test_generate(page):
    open_page(page, "daily-report")
    alternate = choose_alternate_date(page)
    button(page, "查询").click()
    generate = button(page, "手动生成日报")
    expect(generate).to_be_visible()
    page.evaluate("safetyFixture.generateDelay = 2500")
    generate.evaluate("(button) => { button.click(); button.click() }")
    expect(generate).to_be_disabled()
    expect(generate).to_have_attribute("aria-busy", "true")
    assert [call["params"] for call in calls(page, "/daily-report/generate")] == [
        {"report_date": alternate, "push_dingtalk": False},
    ]
    screenshot(page, "05-generating")
    expect(page.get_by_text(f"日报日期 {alternate}", exact=False)).to_be_visible()


def test_narrow_dark(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.emulate_media(color_scheme="dark")
    open_page(page, "daily-report")
    expect(page.locator(".header-subtitle")).to_be_in_viewport()
    button(page, "推送钉钉").click()
    expect(button(page, "确定推送钉钉")).to_be_in_viewport()
    screenshot(page, "06-narrow-dark")


def test_shared_progress_states(page, entry):
    if entry == "safety":
        open_page(page, "safety-config")
        page.locator(".safety-panel .el-table").get_by_text("备货中", exact=True).click()
        launcher = page.get_by_role("dialog", name="备货明细", exact=True).get_by_role("button", name="进度", exact=True)
    else:
        page.goto(f"{FIXTURE}#/stock/production-orders")
        expect(page).to_have_title("生产订单管理")
        expect(page.get_by_text("PO-PROGRESS-001", exact=True)).to_be_visible()
        if entry == "inline":
            button(page, "详情").click()
            launcher = page.locator(".el-drawer").get_by_role("button", name="进度", exact=True)
        else:
            page.get_by_role("tab", name="按生产单产品明细维度").click()
            launcher = button(page, "进度")

    panel = (page.locator(".progress-panel") if entry == "inline"
             else page.get_by_role("dialog", name="工序进度", exact=True))
    bind = panel.get_by_role("link", name="去产品管理绑定工序路线")
    retry = panel.get_by_role("button", name="重试加载")
    base_permissions = ["stock:write", "production:read"]

    def show(mode):
        page.evaluate("mode => { safetyFixture.progressMode = mode }", mode)
        launcher.click()
        expect(panel).to_be_visible()

    def close():
        if entry == "inline":
            panel.get_by_role("button", name="收起").click()
        else:
            panel.locator(".el-dialog__headerbtn").click()
        expect(panel).to_be_hidden()

    show("unbound")
    expect(panel.get_by_text("该产品还没有绑定工序路线", exact=True)).to_be_visible()
    for permissions in ([], ["production_product:read"], ["production:write"],
                        ["production_product:read", "production:write"]):
        page.evaluate("codes => safetyFixture.setPermissions(codes)", base_permissions + permissions)
        if len(permissions) == 2:
            expect(bind).to_have_attribute("href", "#/production/products")
        else:
            expect(bind).to_have_count(0)
            expect(panel.get_by_text("请联系生产管理员绑定工序路线")).to_be_visible()
    close()

    show("not-started")
    expect(panel.get_by_text("还没有开始记录工序进度", exact=False)).to_be_visible()
    expect(retry).to_have_count(0)
    expect(bind).to_have_count(0)
    expect(panel.get_by_role("button", name="刷新", exact=True)).to_have_count(0)
    if entry == "safety":
        screenshot(page, "15-progress-not-started")
    close()

    show("empty-success" if entry == "modal" else "no-steps")
    expect(panel.get_by_text("已绑定的工序路线尚未配置工序", exact=True)).to_be_visible()
    expect(retry).to_have_count(0)
    expect(bind).to_have_count(0)
    if entry == "inline":
        screenshot(page, "16-progress-route-without-steps")
    close()

    show("read-failure")
    expect(panel.get_by_text("工序服务暂不可用", exact=True)).to_be_visible()
    page.evaluate("safetyFixture.progressMode = 'success'")
    retry.click()
    expect(panel.get_by_text("配料", exact=True)).to_be_visible()
    expect(retry).to_have_count(0)


def test_safety_progress_dialog(page):
    test_shared_progress_states(page, "safety")


def test_production_progress_dialog(page):
    test_shared_progress_states(page, "modal")


def test_production_progress_inline(page):
    test_shared_progress_states(page, "inline")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        for test in (test_dirty_navigation, test_page_size_reverts_on_close, test_cart_order_preserves_unsaved_threshold,
                     test_conflict_requires_refresh_before_editing_again, test_preview_and_partial_save, test_late_ai_in_cached_tab,
                     test_sku_parameters_follow_adopted_ai_and_survive_manual_edits, test_push,
                     test_push_stale_status, test_push_failure_remains_retryable, test_generate, test_narrow_dark,
                     test_safety_progress_dialog, test_production_progress_dialog, test_production_progress_inline):
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(error))
            # Deny real API calls and external network access even if a fixture adapter is removed.
            page.route("**/*", lambda route: route.continue_()
                       if route.request.url.startswith(f"{ORIGIN}/")
                       and not route.request.url.startswith(f"{ORIGIN}/api/")
                       else route.abort())
            test(page)
            assert not errors, errors
            page.close()
            print(f"{test.__name__}: passed")
        browser.close()
