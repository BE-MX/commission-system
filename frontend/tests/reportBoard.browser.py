"""Run against a local Vite server; synthetic report data, no backend or login."""
import os

from playwright.sync_api import expect, sync_playwright


def expect_in_viewport(locator):
    expect(locator).to_be_in_viewport(ratio=0.95)


url = os.environ.get('REPORT_BOARD_TEST_URL', 'http://127.0.0.1:3017/tests/fixtures/report-board/index.html')
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, channel='msedge')
    page = browser.new_page(viewport={"width": 390, "height": 560})
    page.goto(url)
    overview = page.get_by_role('heading', name='业绩概览')
    details = page.get_by_role('heading', name='业务员明细数据')
    cards = page.locator('.report-board-metrics')
    rows = page.locator('.report-board-sales-row')
    expect(overview).to_be_visible()
    expect(page.get_by_text('107.5%', exact=True).first).to_be_visible()
    expect(page.locator('.report-board-rank-missing')).to_have_text('数据缺失')
    gmv_attainment = cards.get_by_role('button', name='GMV').locator('.report-board-attainment')
    expect(gmv_attainment).to_contain_text('达标 1 / 2 人')
    expect(gmv_attainment.locator('b')).to_have_text('50.0%')
    expect(gmv_attainment.locator('i')).to_have_css('--attainment-share', '50%')
    expect(cards.get_by_role('button', name='新签客户')).to_contain_text('暂无可统计人员')
    expect(cards.get_by_role('button', name='复购客户').locator('.report-board-attainment')).to_have_count(0)

    cards.get_by_role('button', name='GMV').click()
    expect_in_viewport(details)
    expect_in_viewport(rows.first)
    expect(rows).to_have_count(3)
    expect(rows.nth(0).locator('.report-board-sales-name')).to_have_text('第 1 名示例员工示例战队')
    expect(rows.nth(0).locator('dd')).to_have_text(['186.40 万美元', '200.00 万美元', '93.2%'])
    expect(rows.nth(1).locator('dd')).to_have_text(['95.00 万美元', '80.00 万美元', '118.8%'])
    expect(rows.nth(2).locator('dd')).to_have_text(['—', '未设目标', '暂不可计算'])
    expect(rows.nth(2).locator('.report-board-sales-rank')).to_have_count(0)

    page.get_by_label('指标', exact=True).select_option('repeat_customers')
    expect(rows.first.locator('.report-board-sales-name')).to_have_text('第 1 名直属示例')
    expect(rows.first.locator('dd')).to_have_text(['103 个', '100 个', '103.0%'])
    page.get_by_role('button', name='返回概览').click()
    expect_in_viewport(overview)

    cards.get_by_role('button', name='新签客户').click()
    expect(rows.first.locator('dd')).to_have_text(['0 个', '0 个', '暂不可计算'])
    cards.get_by_role('button', name='复购金额').click()
    expect(rows.first.locator('dd')).to_have_text(['-12.34 USD', '未设目标', '暂不可计算'])
    expect(page.get_by_text('日贡献', exact=False)).to_have_count(0)

    page.get_by_role('button', name='示例战队').click()
    expect_in_viewport(page.get_by_text('示例战队 · 绩效报告', exact=True))
    cards.get_by_role('button', name='GMV').click()
    expect_in_viewport(details)
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text('示例员工')
    page.get_by_role('button', name='示例公司', exact=True).click()
    expect(rows).to_have_count(3)
    for width in [320, 390, 768]:
        page.set_viewport_size({"width": width, "height": 560})
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        assert cards.bounding_box()['x'] == 16

    page.set_viewport_size({"width": 320, "height": 520})
    page.evaluate("window.reportBoardTestRouter.push('/historical-summary')")
    cards.get_by_role('button', name='复购客户').click()
    expect_in_viewport(details)
    expect_in_viewport(rows.first)
    expect(rows.first.locator('dd')).to_have_text(['86 个', '80 个', '107.5%'])

    page.evaluate("window.reportBoardTestRouter.push('/person')")
    cards.get_by_role('button', name='GMV').click()
    expect_in_viewport(rows.first)
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text('示例员工')
    expect(rows.first.locator('.report-board-sales-rank')).to_have_count(0)

    page.evaluate("window.reportBoardTestRouter.push('/historical')")
    cards.get_by_role('button', name='GMV').click()
    expect_in_viewport(page.get_by_text('此报告未保存业务员明细数据。'))
    page.get_by_text('查看原始报告文字', exact=True).click()
    expect(page.get_by_text('历史文字报告', exact=True)).to_be_visible()

    page.evaluate("window.reportBoardTestRouter.push('/unavailable')")
    expect(page.get_by_text('此报告没有可用的看板数据。')).to_be_visible()
    page.evaluate("window.reportBoardTestRouter.push('/slow')")
    page.evaluate("window.reportBoardTestRouter.push('/error')")
    expect(page.get_by_text('你没有权限查看此报告。')).to_be_visible()
    page.wait_for_timeout(500)
    expect(page.get_by_text('你没有权限查看此报告。')).to_be_visible()
    expect(overview).to_have_count(0)
    browser.close()
print('Report board mobile sales ranking checks passed')
