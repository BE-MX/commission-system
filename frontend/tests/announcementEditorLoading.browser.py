"""Check lazy drawer loading, chunk failure recovery, and the draft leave guard."""
import argparse
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def run(base_url):
    editor_chunk = re.compile(r"/AnnouncementEditor(?:\.vue|-[^/]+\.js)$")
    notice = {
        "id": 1, "library_id": 1, "revision_id": 2, "title": "公告加载验收",
        "category_id": 1, "can_edit": True, "status": "draft", "push_dingtalk": False,
        "content_json": {"type": "doc", "content": [{"type": "paragraph"}]},
    }
    endpoints = {
        "/api/announcements/config": {"initialized": True, "library_id": 1},
        "/api/announcements/categories": [{"id": 1, "title": "通知", "active": True}],
        "/api/announcements": {"items": [notice], "total": 1},
        "/api/announcements/1": notice,
        "/api/announcements/inbox/summary": {"total": 1, "unread_count": 0},
        "/api/system/navigation-config/effective": {"nodes": []},
        "/api/commerce-transition/status": {"phase": "legacy_only"},
        "/api/invoice/document-anomalies": {"domains": {}},
        "/api/domestic/customer-requests/pending-count": {"count": 0},
    }
    held, requests, errors = [], [], []
    reject_editor = True

    def intercept(route):
        url = urlsplit(route.request.url)
        if not route.request.url.startswith(base_url + "/"):
            return route.abort()
        if editor_chunk.search(url.path):
            requests.append(url.path)
            if reject_editor:
                held.append(route)
                return
        if url.path == "/api/auth/me":
            return route.fulfill(json={"id": 1, "roles": ["super_admin"], "permissions": []})
        if url.path.startswith("/api/"):
            assert route.request.method == "GET", route.request.url
            return route.fulfill(json={"code": 200, "data": endpoints.get(url.path, {"items": [], "total": 0})})
        return route.continue_()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
        page.add_init_script("""
            localStorage.setItem('ark_access_token', 'local-announcement-editor-fixture');
            sessionStorage.setItem('leshine_welcome_shown_session', '1');
        """)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", intercept)
        page.goto(base_url + "/announcements")
        edit = page.get_by_role("button", name="编辑", exact=True).first
        expect(edit).to_be_visible()
        assert not requests
        with page.expect_request(lambda request: editor_chunk.search(urlsplit(request.url).path)):
            edit.click()
        drawer = page.get_by_role("dialog", name="编辑与审核公告")
        expect(drawer.get_by_role("status")).to_have_text("正在加载公告编辑器…")
        assert len(held) == 1
        held.pop().abort()
        expect(drawer.get_by_role("alert")).to_contain_text("公告编辑器加载失败")

        reject_editor = False
        with page.expect_navigation():
            drawer.get_by_role("button", name="重新加载页面").click()
        expect(edit).to_be_visible()
        assert len(requests) == 1
        edit.click()
        expect(drawer.locator(".tiptap")).to_be_editable()
        assert len(requests) == 2
        drawer.get_by_role("textbox", name="文档标题").fill("有未保存修改")
        page.evaluate("""
            () => { document.querySelector('#app').__vue_app__.config.globalProperties.$router.push('/dashboard') }
        """)
        expect(page.get_by_text("草稿尚未保存，离开会丢失修改。", exact=True)).to_be_visible()
        page.get_by_role("button", name="继续编辑").click()
        expect(page).to_have_url(re.compile(r"/announcements$"))
        expect(drawer.get_by_role("textbox", name="文档标题")).to_have_value("有未保存修改")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:3000")
    run(parser.parse_args().base_url.rstrip("/"))
    print("PASS: deferred editor, loading, chunk failure, reload recovery, dirty route guard")
