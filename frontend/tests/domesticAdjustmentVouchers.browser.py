"""Verify preupload and portrait/switching regressions against local Vite (port 31828)."""

import base64
from io import BytesIO
import json
from urllib.parse import urlparse

from PIL import Image
from playwright.sync_api import expect, sync_playwright


ROOT = 'http://127.0.0.1:31828'
CUSTOMER = {'id': 42, 'owner_user_id': 1, 'shop_name': '隔离测试客户', 'balance': 100, 'status': 1}
WITHDRAWN = {'id': 71, 'customer_id': 42, 'customer_name': CUSTOMER['shop_name'], 'request_type': 'adjust',
             'status': 'withdrawn', 'created_by': 1, 'amount': 150, 'remark': '原申请理由', 'adjustment_voucher_count': 2}


def picture(width, height):
    buffer = BytesIO()
    Image.new('RGB', (width, height), 'blue').save(buffer, format='PNG')
    return buffer.getvalue()


PORTRAIT = picture(90, 200)
LANDSCAPE = picture(200, 90)


def paste_image(target):
    target.evaluate('''(element, data) => {
      const buffer = Uint8Array.from(atob(data), character => character.charCodeAt(0))
      const clipboard = new DataTransfer()
      clipboard.items.add(new File([buffer], 'clipboard', { type: 'image/png' }))
      element.dispatchEvent(new ClipboardEvent('paste', { clipboardData: clipboard, bubbles: true, cancelable: true }))
    }''', base64.b64encode(PORTRAIT).decode())


def main():
    uploads, submitted, resubmitted, fetched = [], [], [], []
    waiting = []

    def intercept(route):
        request = route.request
        if not request.url.startswith(ROOT + '/'):
            return route.abort()
        path = urlparse(request.url).path
        if not path.startswith('/api/'):
            return route.continue_()
        if path == '/api/auth/me':
            return route.fulfill(json={'id': 1, 'username': 'test', 'roles': ['super_admin'], 'permissions': []})
        if path.endswith('/customers/42/adjustment-vouchers'):
            assert request.post_data_buffer.count(b'name="file"') == 1
            uploads.append(f'{len(uploads) + 1:032x}')
            if len(uploads) == 1:
                waiting.append(route)
                return
            data = {'id': uploads[-1]}
        elif path.endswith('/customers/42/adjust'):
            assert request.headers['content-type'].startswith('application/json')
            submitted.append(request.post_data_json)
            data = {}
        elif path.endswith('/customer-requests/71/resubmit'):
            resubmitted.append(request.post_data_buffer.decode())
            data = {}
        elif '/adjustment-vouchers/' in path:
            index = int(path.rsplit('/', 1)[-1])
            fetched.append(index)
            return route.fulfill(body=[PORTRAIT, LANDSCAPE][index], content_type='image/png')
        elif path.endswith('/customers'):
            data = {'items': [CUSTOMER], 'total': 1}
        elif path.endswith('/customer-requests'):
            data = {'items': [WITHDRAWN], 'total': 1}
        else:
            data = {'items': [], 'total': 0, 'count': 0}
        route.fulfill(json={'code': 200, 'data': data, 'message': '测试成功'})

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        page = browser.new_page(viewport={'width': 1280, 'height': 850}, reduced_motion='reduce')
        page.add_init_script('localStorage.setItem("ark_access_token", "browser-fixture"); sessionStorage.setItem("leshine_welcome_shown_session", "1");')
        page.route('**/*', intercept)
        page.goto(f'{ROOT}/domestic/customers')
        page.get_by_role('button', name='更多').first.click()
        page.get_by_role('menuitem', name='调整', exact=True).click()
        dialog = page.get_by_role('dialog', name='临时调整余额 / 等级（提交后需审核）')
        dialog.get_by_role('spinbutton').fill('50')
        dialog.locator('textarea').fill('隔离测试理由')
        dialog.locator('input[type=file]').set_input_files([
            {'name': f'proof-{index}.png', 'mimeType': 'image/png', 'buffer': image}
            for index, image in enumerate([PORTRAIT, LANDSCAPE])
        ])
        submit = dialog.get_by_role('button', name='提交审核')
        expect(submit).to_be_disabled()
        assert len(waiting) == len(uploads) == 1 and not submitted
        waiting.pop().fulfill(json={'code': 200, 'data': {'id': uploads[0]}})
        expect(dialog.locator('.voucher-thumb')).to_have_count(2)
        expect(submit).to_be_enabled()
        submit.click()
        expect(dialog).to_be_hidden()
        assert submitted[0]['voucher_ids'] == uploads[:2]
        print('PASS serial one-file uploads, submit waits, JSON binds uploaded IDs')

        page.set_viewport_size({'width': 375, 'height': 740})
        page.goto(f'{ROOT}/domestic/customer-requests')
        page.get_by_role('button', name='查看凭证（2 张）').first.click()
        preview = page.get_by_role('dialog', name='调整凭证', exact=True)
        picture_button = preview.get_by_role('button', name='放大第 1 张调整凭证')
        expect(picture_button).to_be_visible()
        image = picture_button.locator('img')
        image.evaluate('element => element.decode()')
        assert image.evaluate('''element => {
          const wrapper = element.parentElement.getBoundingClientRect();
          const bounds = element.getBoundingClientRect();
          return element.naturalHeight === 200 && element.naturalWidth === 90 &&
            bounds.height <= wrapper.height + 1 && getComputedStyle(element).objectFit === 'contain';
        }''')
        picture_button.click()
        viewer = page.locator('.el-image-viewer__wrapper')
        expect(viewer).to_be_visible()
        viewer.locator('.el-image-viewer__next').click()
        viewer.locator('img:visible').evaluate('element => element.decode()')
        assert viewer.locator('img:visible').evaluate('element => element.naturalWidth') == 200
        page.keyboard.press('ArrowLeft')
        viewer.locator('img:visible').evaluate('element => element.decode()')
        assert viewer.locator('img:visible').evaluate('element => element.naturalHeight') == 200
        assert fetched == [0, 1]
        viewer.locator('.el-image-viewer__close').click()
        preview.locator('.el-dialog__headerbtn').click()
        print('PASS 375px portrait fits, fullscreen switches both ways and reuses loaded images')

        page.get_by_role('button', name='修改并重提').first.click()
        edit = page.get_by_role('dialog', name='修改已撤回申请')
        edit.get_by_role('button', name='移除原图 1').click()
        paste_image(edit.locator('textarea'))
        expect(edit.locator('.voucher-thumb')).to_have_count(1)
        edit.get_by_role('button', name='重新提交审核').click()
        expect(edit).to_be_hidden()
        request_data = next(line for line in resubmitted[0].splitlines() if line.startswith('{'))
        payload = json.loads(request_data)
        assert payload['keep_voucher_indexes'] == [1] and payload['voucher_ids'] == [uploads[-1]]
        print('PASS withdrew adjustment keeps chosen original and adds a pasted replacement')
        browser.close()


if __name__ == '__main__':
    main()
