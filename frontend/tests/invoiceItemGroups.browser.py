"""Real invoice UI: persistent groups, entry targets, local-only saves and outbound states."""
import re
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

URL = 'http://127.0.0.1:3051/tests/fixtures/invoice-item-groups/index.html'
OUT = Path('tmp/invoice-item-groups')
OUT.mkdir(parents=True, exist_ok=True)


def expect_groups(drawer, expected):
    normalize = lambda values: [re.sub(r'\s+', '', value) for value in values]
    expect(drawer.locator('.item-group-tab')).to_have_count(len(expected))
    actual = drawer.locator('.item-group-tab').all_inner_texts()
    assert normalize(actual) == normalize(expected), (actual, expected)

with sync_playwright() as p:
    browser = p.chromium.launch(channel='msedge', headless=True)
    for width in (1440, 390):
        page = browser.new_page(viewport={'width': width, 'height': 1000}, reduced_motion='reduce')
        page.set_default_timeout(12000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(URL)
        page.wait_for_load_state('networkidle')
        page.evaluate('invoiceGroupTest.editor.openEdit(7)')
        drawer = page.locator('.el-drawer:visible')
        expect_groups(drawer, ['全部明细 2', 'A首批 2'])
        expect(drawer.locator('.outbound-linked-row')).to_have_count(2)
        expect(drawer.get_by_text('已发货 5/5', exact=True)).to_be_visible()
        expect(drawer.get_by_text('已发 1/3', exact=True)).to_be_visible()

        drawer.get_by_role('button', name='新建分组', exact=True).click()
        prompt = page.locator('.el-message-box:visible')
        prompt.locator('input').fill('B补单')
        prompt.get_by_role('button', name='新建分组', exact=True).click()
        expect_groups(drawer, ['全部明细 2', 'A首批 2', 'B补单 0'])

        drawer.get_by_role('button', name='从 Excel 粘贴', exact=True).click()
        dialog = page.locator('.invoice-paste-dialog:visible')
        expect(dialog.locator('.context-bar')).to_contain_text('B补单')
        dialog.locator('textarea').fill('Product\tLength\tColor\tWeight\tQuantity\tUnit Price\nImported B1\t18\t#1B\t100g\t2\t30')
        dialog.get_by_role('button', name='校验数据', exact=True).click()
        dialog.get_by_role('button', name='加入当前分组', exact=True).click()
        expect_groups(drawer, ['全部明细 3', 'A首批 2', 'B补单 1'])

        drawer.get_by_role('button', name='明细操作', exact=True).click()
        page.get_by_role('menuitem', name='复制一行', exact=True).click()
        expect_groups(drawer, ['全部明细 4', 'A首批 2', 'B补单 2'])
        drawer.get_by_role('button', name='添加空行', exact=True).click()
        expect_groups(drawer, ['全部明细 5', 'A首批 2', 'B补单 3'])
        rows = drawer.locator('.line-table .el-table__body tr')
        rows.last.get_by_role('button', name='删除产品', exact=True).click()
        expect_groups(drawer, ['全部明细 4', 'A首批 2', 'B补单 2'])

        drawer.get_by_role('button', name='保存', exact=True).click()
        page.wait_for_function('invoiceGroupTest.saved.some(call => call.method === "put")')
        page.evaluate('invoiceGroupTest.editor.closeEditor()')
        page.evaluate('invoiceGroupTest.editor.openEdit(7)')
        drawer = page.locator('.el-drawer:visible')
        expect_groups(drawer, ['全部明细 4', 'A首批 2', 'B补单 2'])
        expect(drawer.locator('.line-table .el-table__body tr')).to_have_count(2)

        drawer.get_by_role('button', name='重命名', exact=True).click()
        prompt = page.locator('.el-message-box:visible')
        prompt.locator('input').fill('B改名')
        prompt.get_by_role('button', name='保存名称', exact=True).click()
        expect_groups(drawer, ['全部明细 4', 'A首批 2', 'B改名 2'])

        selected_rows = drawer.locator('.line-table .el-table__body tr')
        for index in range(selected_rows.count()):
            selected_rows.nth(index).get_by_role('checkbox').evaluate('(input) => input.click()')
        expect(drawer.locator('.selection-hint')).to_have_text('已选 2 行')
        drawer.locator('.item-group-move').click()
        page.get_by_role('option', name='A首批', exact=True).click()
        expect_groups(drawer, ['全部明细 4', 'A首批 4', 'B改名 0'])
        drawer.get_by_role('button', name='保存', exact=True).click()
        page.wait_for_function('invoiceGroupTest.saved.at(-1).method === "patch"')
        assert page.evaluate('invoiceGroupTest.saved.at(-1).payload.expected_version') == 'a' * 64
        assert page.evaluate('invoiceGroupTest.saved.at(-1).payload.items.every(row => row.group_key === "a")')

        drawer.get_by_role('button', name='删除空组', exact=True).click()
        page.get_by_role('button', name='确定删除', exact=True).click()
        drawer.get_by_role('button', name='保存', exact=True).click()
        page.wait_for_function('invoiceGroupTest.saved.at(-1).method === "patch"')
        expect_groups(drawer, ['全部明细 4', 'A首批 4'])
        assert page.evaluate('invoiceGroupTest.saved.filter(call => call.method === "patch").length') == 2
        assert page.evaluate('invoiceGroupTest.calls.filter(call => call.method === "post" && call.url.endsWith("/linked-sync")).length') == 0
        assert page.evaluate('invoiceGroupTest.editor.form.items.length') == 4

        page.evaluate('invoiceGroupTest.outboundMode = "unknown"')
        drawer.get_by_role('button', name='刷新库存与出库进度', exact=True).click()
        expect(drawer.locator('.outbound-linked-row')).to_have_count(0)
        expect(drawer.get_by_text('状态待核对', exact=True)).to_have_count(4)
        expect(drawer.locator('.item-group-navigation')).to_be_visible()
        expect(drawer.get_by_role('button', name='新建分组', exact=True)).to_be_visible()
        page.screenshot(path=str(OUT / f'groups-{width}.png'), full_page=True)

        page.evaluate('invoiceGroupTest.editor.closeEditor()')
        page.evaluate('invoiceGroupTest.editor.openLegacyCreate("stock")')
        legacy = page.locator('.el-drawer:visible')
        expect(legacy.locator('.item-group-tab')).to_have_count(2)
        expect(legacy.get_by_role('button', name='新建分组', exact=True)).to_be_visible()
        assert not errors, errors
        page.close()

        page = browser.new_page(viewport={'width': width, 'height': 1000}, reduced_motion='reduce',
                                color_scheme='dark' if width == 390 else 'light')
        page.set_default_timeout(12000)
        page.goto(f'{URL}?scenario=presale-history')
        drawer = page.locator('.el-drawer:visible')
        expect_groups(drawer, ['全部明细 4', '2026-11-11 1', '2026-12-03 3'])
        drawer.get_by_role('tab', name=re.compile('2026-11-11')).click()
        expect(drawer.get_by_text('November shipment', exact=True)).to_be_visible()
        expect(drawer.locator('.line-table .el-table__body tr')).to_have_count(1)
        history = drawer.locator('.line-table .shipped-history-row')
        expect(history).to_contain_text('November shipment')
        expect(history).to_contain_text('已发货')
        expect(history.locator('input:not([type="checkbox"])')).to_have_count(0)
        expect(history.get_by_role('checkbox')).to_be_disabled()
        expect(history.get_by_role('button', name='删除产品', exact=True)).to_have_count(0)
        expect(drawer.locator('.invoice-hair-table .el-table')).to_have_count(1)
        expect(drawer.get_by_role('button', name='删除空组', exact=True)).to_have_count(0)

        drawer.get_by_role('tab', name=re.compile('2026-12-03')).click()
        expect(drawer.get_by_text('November shipment', exact=True)).to_have_count(0)
        expect(drawer.locator('.line-table .el-table__body tr')).to_have_count(3)
        expect(drawer.locator('.line-table .shipped-history-row')).to_have_count(1)
        # Historical and pending portions share a source ID but never share selection identity.
        drawer.locator('.invoice-hair-table .line-table .el-table__header-wrapper').get_by_role('checkbox').evaluate('(input) => input.click()')
        expect(drawer.locator('.selection-hint')).to_have_text('已选 2 行')
        expect(drawer.locator('.line-table .shipped-history-row').get_by_role('checkbox')).not_to_be_checked()
        drawer.get_by_role('button', name='取消选择', exact=True).click()
        expect(drawer.get_by_text('已发 1/3', exact=True)).to_be_visible()
        pending_checkbox = drawer.locator('.invoice-hair-table .line-table .el-table__body tr:not(.shipped-history-row)').first.get_by_role('checkbox')
        pending_checkbox.focus()
        pending_checkbox.press('Space')
        expect(drawer.locator('.selection-hint')).to_have_text('已选 1 行')
        drawer.get_by_role('button', name='取消选择', exact=True).click()
        drawer.locator('.outbound-filter').click()
        page.get_by_role('option', name='已发货', exact=True).click()
        expect(drawer.locator('.invoice-hair-table .line-table .el-table__body tr')).to_have_count(1)
        expect(drawer.locator('.shipped-history-row')).to_have_count(1)
        drawer.locator('.outbound-filter').click()
        page.get_by_role('option', name='全部出库状态', exact=True).click()
        expect(drawer.locator('.invoice-hair-table .line-table .el-table__body tr')).to_have_count(3)
        assert page.evaluate('invoiceGroupTest.editor.form.items.length') == 2
        drawer.get_by_role('button', name='保存', exact=True).click()
        page.wait_for_function('invoiceGroupTest.saved.some(call => call.method === "put")')
        payload = page.evaluate('invoiceGroupTest.saved.at(-1).payload')
        assert payload['expected_presale_shipped'] == {'2': 1}
        assert [(row['id'], row['quantity']) for row in payload['items']] == [(2, 2), (3, 4)]
        assert not page.evaluate('invoiceGroupTest.calls.some(call => call.method === "post" && /sync$/.test(call.url))')
        page.evaluate("""invoiceGroupTest.editor.form.presale_history.push(...Array.from({length: 21}, (_, i) => ({
          id: 1000 + i, group_key: 'b', product_name: 'Archive ' + i, quantity: 10 + i, amount: 300 + i,
          archived: true,
        })))""")
        expect(drawer.locator('.invoice-hair-table .line-table .el-table__body tr')).to_have_count(20)
        drawer.locator('.invoice-hair-table .line-pagination .btn-next').click()
        expect(drawer.locator('.invoice-hair-table .line-table .el-table__body tr')).to_have_count(4)
        expect(drawer.locator('.invoice-hair-table .line-table .el-table__body tr:not(.shipped-history-row)')).to_have_count(2)
        drawer.locator('.invoice-hair-table .line-table th').filter(has_text='数量').locator('.descending').click(force=True)
        expect(drawer.locator('.invoice-hair-table .line-table .el-table__body tr').first).to_contain_text('Archive 20')
        expect(drawer.locator('.invoice-hair-table .line-table .el-table__body tr').first.get_by_role('checkbox')).to_be_disabled()
        assert page.evaluate('invoiceGroupTest.editor.form.items.length') == 2
        page.screenshot(path=str(OUT / f'presale-primary-{width}.png'), full_page=True)
        page.close()
    browser.close()
print('PASS: group editing, local PATCH, shipped history and pending-only save, legacy and mobile')
