import io
import json
from datetime import date
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from sqlalchemy.orm import sessionmaker

from app.ai import call_service
from app.ai.models import AiPreset, AiProvider
from app.bootstrap import seed_ai
from app.domestic import file_service

from app.domestic_followup import ai_parse_service, attachment_service, followup_service, jobs, task_service
from app.domestic_followup.models import DomesticFollowup, DomesticFollowupAttachment, DomesticFollowupItem
from tests.domestic_followup_helpers import followup_client, grant, make_customer, make_user, seed_dicts

TODAY = date(2026, 10, 30)


@pytest.fixture(autouse=True)
def _patch(monkeypatch):
    monkeypatch.setattr(followup_service, "beijing_today", lambda: TODAY)
    monkeypatch.setattr(followup_service, "_enqueue_urgent", lambda *a, **k: None)


def _record_jobs(monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "submit", lambda fn, *args: calls.append((fn, args)))
    return calls


def _plan(db, owner, customer):
    task, _ = task_service.upsert_task(
        db, source_key="plan:review", task_type="plan", customer_id=customer.id,
        assignee_user_id=owner.id, title="约定跟进", due_date=TODAY,
    )
    db.commit()
    return task


def _upload_chat(client, monkeypatch, tmp_path):
    monkeypatch.setattr(file_service, "storage_root", lambda: tmp_path)
    monkeypatch.setattr(file_service.cloud_files, "put_bytes", lambda *args: False)
    monkeypatch.setattr(file_service.cloud_files, "read_path", lambda _ns, rel, root: root / rel)
    monkeypatch.setattr(attachment_service.screenshot_ocr, "inspect_screenshot",
                        lambda content: SimpleNamespace(text="客户：月底再联系", unreadable_note=None))
    image = io.BytesIO()
    Image.new("RGB", (360, 210), "white").save(image, format="PNG")
    uploaded = client.post("/api/domestic-followup/attachments", files={"file": ("chat.png", image.getvalue(), "image/png")})
    return uploaded.json()["data"]["id"]


@pytest.mark.parametrize("mode", ["screenshot", "text", "explicit", "manual", "unbound"])
def test_review_customer_survives_upload_and_parse_without_ai_match(db, monkeypatch, tmp_path, mode):
    # Match SessionLocal: a query must not implicitly persist pending draft fields.
    db.autoflush = False
    seed_dicts(db)
    user = make_user(db, "fu_review")
    customer = make_customer(db, user, "待办门店")
    task = _plan(db, user, customer)
    queued = _record_jobs(monkeypatch)
    monkeypatch.setattr(ai_parse_service, "chat", lambda **kwargs: {"content": '{"summary":"月底再联系"}'})
    with followup_client(db, user) as client:
        root = "/api/domestic-followup"
        row = client.get(f"{root}/tasks?due=all").json()["data"]["items"][0]
        assert (row["id"], row["customer_id"], row["shop_name"]) == (task.id, customer.id, customer.shop_name)
        payload = {"request_id": "review-upload", "followup_date": "2026-10-29", "channel": "微信"}
        if mode not in ("manual", "unbound"):
            payload["source_task_id"] = row["id"]
        if mode in ("explicit", "manual"):
            payload["customer_id"] = row["customer_id"]
        payload["result_code"] = "有效沟通"
        if mode == "text":
            payload["raw_text"] = "客户：月底再联系"
        else:
            payload["attachment_ids"] = [_upload_chat(client, monkeypatch, tmp_path)]
        created = client.post(f"{root}/drafts", json=payload).json()["data"]
        assert created["ai_status"] == "running"
        expected = None if mode == "unbound" else customer.id
        stored = db.query(DomesticFollowup.customer_id, DomesticFollowup.result_code).filter_by(id=created["id"]).one()
        assert tuple(stored) == (expected, payload["result_code"])
        job, args = queued[-1]
        assert job is ai_parse_service.run_parse
        job(*args, session_factory=sessionmaker(bind=db.get_bind(), autoflush=False))
        review = client.get(f"{root}/drafts/{created['id']}").json()["data"]
        assert review["ai_status"] == "done", review["ai_error"]
        assert review["ai_result"]["summary"] == "月底再联系"
        assert review["source_task_id"] == payload.get("source_task_id")
        if mode != "text":
            assert review["attachments"][0]["ocr_text"] == "客户：月底再联系"
        assert (created["customer_id"], review["customer_id"], review["ai_result"]["customer_id"]) == (expected,) * 3


def test_resume_task_draft_uses_verified_customer_without_rewriting_history(db, monkeypatch, tmp_path):
    seed_dicts(db)
    user = make_user(db, "fu_resume")
    customer = make_customer(db, user, "待办门店")
    customer.lifecycle_status = "潜在"
    other = make_customer(db, user, "同事门店")
    task = _plan(db, user, customer)
    queued = _record_jobs(monkeypatch)
    with followup_client(db, user) as client:
        root = "/api/domestic-followup/drafts"
        attachment = _upload_chat(client, monkeypatch, tmp_path)
        job, args = queued[-1]
        job(*args, session_factory=sessionmaker(bind=db.get_bind()))
        draft = client.post(root, json={"request_id": "resume-review", "attachment_ids": [attachment],
                            "followup_date": "2026-10-29", "channel": "微信"}).json()["data"]
        row = db.get(DomesticFollowup, draft["id"])
        row.source_task_id = task.id
        row.ai_status = "done"
        row.ai_result = {"summary": "月底再联系", "customer_id": other.id}
        db.commit()
        for potential_only in (False, True):
            listed = client.get(root, params={"potential_only": potential_only}).json()["data"]
            assert [(d["id"], d["customer_id"], d["shop_name"]) for d in listed] == [
                (row.id, customer.id, customer.shop_name)]
        url = f"{root}/{row.id}"
        review = client.get(url).json()["data"]
        assert (review["customer_id"], review["shop_name"]) == (customer.id, customer.shop_name)
        assert review["ai_result"]["customer_id"] == customer.id
        assert review["attachments"][0]["ocr_text"] == "客户：月底再联系"
        assert review["followup_date"] == "2026-10-29" and review["channel"] == "微信"
        assert review["ai_result"]["summary"] == "月底再联系"
        db.refresh(row)
        assert row.customer_id is None and row.ai_result["customer_id"] == other.id
        body = {"version": 1, "customer_id": other.id, "result_code": "有效沟通", "summary": "月底再联系"}
        assert client.post(f"{url}/confirm", json=body).status_code == 400
        body["customer_id"] = customer.id
        assert client.post(f"{url}/confirm", json=body).status_code == 200
        db.refresh(row)
        db.refresh(task)
        assert (row.status, row.version, row.customer_id, row.source_task_id) == ("confirmed", 2, customer.id, task.id)
        assert (task.status, task.customer_id, task.closed_by_followup_id) == ("done", customer.id, row.id)


def test_missing_customer_does_not_bypass_task_access(db, monkeypatch):
    seed_dicts(db)
    owner, other = make_user(db, "fu_owner"), make_user(db, "fu_other")
    customer = make_customer(db, owner, "待办门店")
    wrong = make_customer(db, owner, "另一个客户")
    task = _plan(db, owner, customer)
    queued = _record_jobs(monkeypatch)
    root = "/api/domestic-followup/drafts"
    payload = {"request_id": "review-denied", "source_task_id": task.id, "raw_text": "原文"}
    with followup_client(db, other) as client:
        assert client.post(root, json=payload).status_code == 403
    with followup_client(db, owner) as client:
        assert client.post(root, json={**payload, "customer_id": wrong.id}).status_code == 400
        task.status = "done"
        db.commit()
        assert client.post(root, json=payload).status_code == 400
    assert not queued and db.query(DomesticFollowup).count() == 0


def test_resume_incomplete_task_draft_rechecks_current_permissions(db, monkeypatch):
    seed_dicts(db)
    owner, agent = make_user(db, "fu_plan_owner"), make_user(db, "fu_agent")
    customer = make_customer(db, owner, "待办门店")
    task = _plan(db, agent, customer)
    customer.lifecycle_status = "潜在"
    db.commit()
    _record_jobs(monkeypatch)
    root = "/api/domestic-followup/drafts"
    with followup_client(db, agent) as client:
        draft = client.post(root, json={"request_id": "review-rights", "raw_text": "原文"}).json()["data"]
        row = db.get(DomesticFollowup, draft["id"])
        row.source_task_id = task.id
        row.ai_status = "failed"
        row.ai_result = {"summary": "原文摘要", "customer_id": customer.id, "customer_confidence": 0.9}
        db.commit()
        url = f"{root}/{row.id}"
        assert client.get(url).status_code == 403  # 普通开发计划不能代替客户跟进权限
        task.purpose = "maintenance"
        db.commit()
        assert client.get(url).json()["data"]["customer_id"] == customer.id
    with followup_client(db, agent, permissions=("domestic_followup:read",)) as client:
        assert client.get(url).status_code == 403
    with followup_client(db, agent) as client:
        task.assignee_user_id = owner.id
        db.commit()
        assert client.get(url).status_code == 403
        listed = client.get(root).json()["data"][0]
        assert listed["customer_id"] is None
        assert listed["ai_result"] == {"summary": "原文摘要", "customer_id": None, "customer_confidence": None}
        assert client.get(root, params={"potential_only": True}).json()["data"] == []
        task.status = "done"
        db.commit()
        assert client.get(url).status_code == 400
        assert client.get(root).json()["data"][0]["shop_name"] is None
        db.refresh(row)
        assert row.customer_id is None and row.raw_text == "原文"
        assert row.ai_result["customer_id"] == customer.id


def test_inaccessible_task_drafts_do_not_displace_an_older_prospect(db):
    owner, agent = make_user(db, "prospect_owner"), make_user(db, "prospect_agent")
    hidden = make_customer(db, owner, "已转交门店")
    visible = make_customer(db, agent, "本人门店")
    hidden.lifecycle_status = visible.lifecycle_status = "潜在"
    task = _plan(db, owner, hidden)
    db.add(DomesticFollowup(author_user_id=agent.id, customer_id=visible.id, followup_date=TODAY,
                            request_id="review-visible"))
    db.flush()
    for i in range(20):
        db.add(DomesticFollowup(author_user_id=agent.id, source_task_id=task.id, followup_date=TODAY,
                                request_id=f"review-transferred-{i}"))
    db.commit()
    with followup_client(db, agent) as client:
        rows = client.get("/api/domestic-followup/drafts?potential_only=true").json()["data"]
        assert [row["customer_id"] for row in rows] == [visible.id]


def test_direct_save_submits_ocr_only_when_screenshots_pending(db, monkeypatch):
    seed_dicts(db)
    user = make_user(db, "fu_rt_ocr")
    customer = make_customer(db, user, "路由店OCR")
    att = DomesticFollowupAttachment(uploader_user_id=user.id, seq=1, file_path="fu/o.png", mime_type="image/png")
    db.add(att)
    db.flush()
    calls = _record_jobs(monkeypatch)
    with followup_client(db, user) as client:
        plain = client.post("/api/domestic-followup/followups", json={
            "result_code": "有效沟通",
            "request_id": "rt-ocr-plain", "customer_id": customer.id, "raw_text": "无截图"})
        assert plain.status_code == 200 and calls == []
        shot = client.post("/api/domestic-followup/followups", json={
            "result_code": "有效沟通",
            "request_id": "rt-ocr-shot", "customer_id": customer.id, "raw_text": "带截图",
            "attachment_ids": [att.id]})
        assert shot.status_code == 200
    assert calls == [(attachment_service.run_ocr, ([att.id],))]


def test_requires_permission(db):
    user = make_user(db, "fu_rt_a")
    with followup_client(db, user, permissions=()) as client:
        assert client.get("/api/domestic-followup/tasks").status_code == 403


def test_direct_save_and_list(db):
    seed_dicts(db)
    user = make_user(db, "fu_rt_b")
    customer = make_customer(db, user, "路由店B")
    with followup_client(db, user) as client:
        resp = client.post("/api/domestic-followup/followups", json={
            "result_code": "有效沟通",
            "request_id": "rt-direct-b", "customer_id": customer.id, "raw_text": "回访正常",
            "next_date": "2026-11-02", "next_plan": "问补货"})
        assert resp.status_code == 200 and resp.json()["code"] == 200
        listed = client.get("/api/domestic-followup/followups", params={"customer_id": customer.id}).json()["data"]
        assert listed["total"] == 1
        tasks = client.get("/api/domestic-followup/tasks", params={"due": "all"}).json()["data"]
        assert tasks["items"][0]["task_type"] == "plan"


def test_draft_starts_background_parse_and_conflict_maps_409(db, monkeypatch):
    seed_dicts(db)
    user = make_user(db, "fu_rt_c")
    customer = make_customer(db, user, "路由店C")
    calls = _record_jobs(monkeypatch)
    with followup_client(db, user) as client:
        draft = client.post("/api/domestic-followup/drafts",
                            json={"request_id": "rt-draft-c", "raw_text": "聊天"}).json()["data"]
        assert [(fn, args[0]) for fn, args in calls] == [(ai_parse_service.run_parse, draft["id"])]
        assert draft["ai_status"] == "running"
        replay = client.post("/api/domestic-followup/drafts", json={"request_id": "rt-draft-c", "raw_text": "聊天"})
        assert replay.json()["data"]["id"] == draft["id"] and len(calls) == 1  # 重放不重复调模型
        bad = client.post(f"/api/domestic-followup/drafts/{draft['id']}/confirm",
                          json={"result_code": "有效沟通", "version": 9, "customer_id": customer.id})
        assert bad.status_code == 409
        good = client.post(f"/api/domestic-followup/drafts/{draft['id']}/confirm",
                           json={"result_code": "有效沟通", "version": draft["version"], "customer_id": customer.id})
        assert good.status_code == 200 and good.json()["data"]["status"] == "confirmed"


@pytest.mark.parametrize("failed_ocr", [None, 1], ids=["all_readable", "mixed_failure"])
def test_images_produce_a_reviewable_draft(db, monkeypatch, tmp_path, failed_ocr):
    seed_dicts(db)
    user = make_user(db, "fu_rt_screenshots")
    customer = make_customer(db, user, "测试客户")
    provider = AiProvider(name="Text provider", api_base="https://example.invalid/v1")
    db.add(provider)
    db.flush()
    db.add(AiPreset(preset_name="domestic_followup_parse", provider_id=provider.id, model="text-only-model",
                    parameters={"max_tokens": 4096}, system_prompt=seed_ai._DOMESTIC_FOLLOWUP_PARSE_SYSTEM_PROMPT))
    db.commit()
    monkeypatch.setattr(file_service, "storage_root", lambda: tmp_path)
    monkeypatch.setattr(file_service.cloud_files, "put_bytes", lambda *args: False)
    monkeypatch.setattr(file_service.cloud_files, "read_path", lambda _ns, rel, root: root / rel)
    jobs_to_run = _record_jobs(monkeypatch)
    screenshots, transcripts, requests = [], ["客户：想补货，月底确认", "客户：请解释报价规格"], []

    def inspect(content):
        index = screenshots.index(content)
        if index == failed_ocr:
            raise ValueError("无法识别截图")
        return SimpleNamespace(text=transcripts[index], unreadable_note=None)
    monkeypatch.setattr(attachment_service.screenshot_ocr, "inspect_screenshot", inspect)

    def model_response(_url, *, body, **_kwargs):
        requests.append(body)
        assert body["model"] == "text-only-model"
        assert "image_url" not in json.dumps(body)
        assert transcripts[0] in json.dumps(body, ensure_ascii=False)
        output = {"summary": "月底确认补货", "customer_hint": {
            "matched_customer_id": customer.id, "confidence": 0.96},
            "ocr": [{"attachment_index": 0, "text": "模型编造的转写不得覆盖识别结果"}]}
        return {"choices": [{"message": {"content": json.dumps(output)}, "finish_reason": "stop"}]}
    monkeypatch.setattr(call_service, "post_json", model_response)
    with followup_client(db, user) as client:
        attachment_ids = []
        for index in range(2):
            image = Image.new("RGB", (360 + index, 210), "white")
            encoded = io.BytesIO()
            image.save(encoded, format="PNG")
            screenshots.append(encoded.getvalue())
            response = client.post("/api/domestic-followup/attachments",
                                   files={"file": (f"chat-{index}.png", screenshots[-1], "image/png")})
            assert response.status_code == 200
            attachment_ids.append(response.json()["data"]["id"])
        assert jobs_to_run == [(attachment_service.run_ocr, ([ident],)) for ident in attachment_ids]
        response = client.post("/api/domestic-followup/drafts", json={
            "request_id": "rt-screenshots", "attachment_ids": attachment_ids})
        assert response.status_code == 200, response.text
        draft = response.json()["data"]
        # The parse job must finish pending OCR itself even when upload jobs have not run yet.
        job, args = jobs_to_run[-1]
        assert job is ai_parse_service.run_parse
        job(*args, session_factory=sessionmaker(bind=db.get_bind()))
        draft = client.get(f"/api/domestic-followup/drafts/{draft['id']}").json()["data"]
    assert draft["ai_status"] == "done", draft["ai_error"]
    assert draft["ai_result"]["summary"] == "月底确认补货"
    assert draft["ai_result"]["customer_id"] == customer.id
    assert len(requests) == 1
    assert [row["ocr_text"] for row in draft["attachments"]] == [
        text if index != failed_ocr else None for index, text in enumerate(transcripts)]
    assert [row["ocr_status"] for row in draft["attachments"]] == [
        "failed" if index == failed_ocr else "done" for index in range(2)]
    assert bool(draft["ai_result"]["unreadable"]) is (failed_ocr is not None)
    for attachment, content in zip(draft["attachments"], screenshots):
        row = db.get(DomesticFollowupAttachment, attachment["id"])
        assert (tmp_path / row.file_path).read_bytes() == content


@pytest.mark.parametrize(("thinking", "long_text"), [
    (None, False), ({"type": "enabled"}, False), (None, True),
], ids=["default", "explicit", "near_input_limit"])
def test_text_only_draft_recovers_from_truncated_json(db, monkeypatch, thinking, long_text):
    seed_dicts(db)
    user = make_user(db, "fu_rt_text")
    customer = make_customer(db, user, "测试客户")
    provider = AiProvider(name="DeepSeek test", api_base="https://api.deepseek.com", timeout_sec=120)
    db.add(provider)
    db.flush()
    parameters = {"max_tokens": 4096}
    if thinking is not None:
        parameters["request_parameters"] = {"thinking": thinking}
    db.add(AiPreset(preset_name="domestic_followup_parse", provider_id=provider.id, model="deepseek-flash",
                    parameters=parameters, system_prompt=seed_ai._DOMESTIC_FOLLOWUP_PARSE_SYSTEM_PROMPT))
    db.commit()
    jobs_to_run = _record_jobs(monkeypatch)
    raw_text = "客户确认试用效果正常，下周三反馈是否补货。"
    if long_text:
        raw_text = ("已讨论补货规格。\n" * 2400)[:19_900] + raw_text
    requests = []
    clock_ticks = iter((100.0, 122.0))
    monkeypatch.setattr(attachment_service, "monotonic", lambda: next(clock_ticks))

    def model_response(_url, *, body, timeout_sec, **_kwargs):
        requests.append((body, timeout_sec))
        instructions = " ".join(msg["content"] for msg in body["messages"] if msg["role"] == "system")
        assert "screenshot_transcripts" in instructions
        assert ("请通读完整原文" in instructions) is long_text
        assert body["messages"][-1]["content"][0]["text"].endswith(raw_text)
        assert all(part["type"] == "text" for part in body["messages"][-1]["content"])
        if len(requests) == 1:
            return {"choices": [{"message": {"content": '{"summary": "未结束'}, "finish_reason": "length"}],
                    "usage": {"completion_tokens": 4096}}
        output = {"summary": "试用正常，待确认是否补货"}
        return {"choices": [{"message": {"content": json.dumps(output)}, "finish_reason": "stop"}]}

    monkeypatch.setattr(call_service, "post_json", model_response)
    with followup_client(db, user) as client:
        response = client.post("/api/domestic-followup/drafts", json={
            "request_id": "rt-text-only", "customer_id": customer.id, "raw_text": raw_text,
        })
        assert response.status_code == 200
        draft = response.json()["data"]
        [(job, args)] = jobs_to_run
        job(*args, session_factory=sessionmaker(bind=db.get_bind()))
        draft = client.get(f"/api/domestic-followup/drafts/{draft['id']}").json()["data"]

    assert draft["ai_status"] == "done", draft["ai_error"]
    assert draft["ai_result"]["summary"] == "试用正常，待确认是否补货"
    assert draft["raw_text"] == raw_text and draft["attachments"] == []
    assert len(requests) == 2
    for body, _ in requests:
        assert body["thinking"] == (thinking or {"type": "disabled"})
        assert body["response_format"] == {"type": "json_object"}
    assert [timeout for _, timeout in requests] == [120, 98]


def test_writing_other_owners_customer_is_403(db):
    seed_dicts(db)
    owner = make_user(db, "fu_rt_d1")
    other = make_user(db, "fu_rt_d2")
    customer = make_customer(db, owner, "路由店D")
    with followup_client(db, other) as client:
        resp = client.post("/api/domestic-followup/followups",
                           json={"result_code": "有效沟通", "request_id": "rt-direct-d", "customer_id": customer.id, "raw_text": "x"})
        assert resp.status_code == 403 and "fu_rt_d1" in resp.json()["detail"]


def test_config_write_requires_admin(db):
    user = make_user(db, "fu_rt_e")
    with followup_client(db, user) as client:
        assert client.put("/api/domestic-followup/config", json={"receipt_delay_days": 4}).status_code == 403
    with followup_client(db, user, permissions=("domestic_followup:read", "domestic_followup:admin")) as client:
        resp = client.put("/api/domestic-followup/config", json={"receipt_delay_days": 4})
        assert resp.status_code == 200 and resp.json()["data"]["receipt_delay_days"] == 4


def test_cannot_read_other_users_draft(db):
    seed_dicts(db)
    author = make_user(db, "fu_rt_f1")
    other = make_user(db, "fu_rt_f2")
    draft = DomesticFollowup(author_user_id=author.id, followup_date=TODAY, request_id="rt-draft-f",
                             status="draft", ai_status="none", version=1)
    db.add(draft)
    db.flush()
    with followup_client(db, other) as client:
        assert client.get(f"/api/domestic-followup/drafts/{draft.id}").status_code == 404


def test_cannot_read_other_users_screenshot(db):
    author = make_user(db, "fu_rt_g1")
    other = make_user(db, "fu_rt_g2")
    att = DomesticFollowupAttachment(uploader_user_id=author.id, seq=1, file_path="fu/g.png", mime_type="image/png")
    db.add(att)
    db.flush()
    with followup_client(db, other) as client:
        assert client.get(f"/api/domestic-followup/attachments/{att.id}/file").status_code == 403


def test_cannot_resolve_item_outside_scope(db):
    owner = make_user(db, "fu_rt_h1")
    other = make_user(db, "fu_rt_h2")
    customer = make_customer(db, owner, "路由店H")
    followup = DomesticFollowup(author_user_id=owner.id, customer_id=customer.id, followup_date=TODAY,
                                request_id="rt-item-h", status="confirmed", version=2)
    db.add(followup)
    db.flush()
    item = DomesticFollowupItem(followup_id=followup.id, customer_id=customer.id, seq=1, kind="issue",
                                text="掉色", category="质量", severity="一般", status="open",
                                handler_user_id=owner.id)
    db.add(item)
    db.flush()
    with followup_client(db, other) as client:
        resp = client.post(f"/api/domestic-followup/items/{item.id}/resolve",
                           json={"status": "resolved", "resolution": "x"})
        assert resp.status_code == 403
    db.refresh(item)
    assert item.status == "open"


def test_user_search_for_transfer(db):
    user = make_user(db, "fu_rt_f")
    grant(db, make_user(db, "fu_rt_qc"), "domestic_followup:write")
    make_user(db, "fu_rt_qc_reader")  # 没有跟进权限：转过去也处理不了，不该出现在候选里
    with followup_client(db, user) as client:
        rows = client.get("/api/domestic-followup/users", params={"q": "qc"}).json()["data"]
        assert [r["real_name"] for r in rows] == ["fu_rt_qc"]
