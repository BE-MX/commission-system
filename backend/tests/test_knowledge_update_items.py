"""KH-10 update queue contracts on isolated in-memory SQLite only."""

import json
import os
import time
from datetime import datetime, timezone
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import sessionmaker

from app.announcement import models as announcement_models
from app.announcement import service as announcement_service
from app.announcement.router import router as announcement_router
from app.auth.dependencies import get_current_user
from app.auth.models import ArkUser
from app.core.database import get_db
from app.insight.models import MeetingMinutes
from app.knowledge import service as knowledge_service
from app.knowledge import update_item_service
from app.knowledge.update_item_service import UpdateGenerationError
from app.knowledge.models import KnowledgeDocument, KnowledgeLibraryMember, KnowledgeUpdateItem
from app.knowledge.router import router as knowledge_router
from app.knowledge.service import ForbiddenError, KnowledgeError


ADMIN = {"sub": "1", "roles": [], "permissions": ["knowledge:admin", "knowledge:review", "announcement:admin"]}
EDITOR = {"sub": "2", "roles": [], "permissions": ["knowledge:read", "announcement:write"]}
READER = {"sub": "3", "roles": [], "permissions": ["knowledge:read"]}
MINUTES_ADMIN = {"sub": "4", "roles": [], "permissions": ["insight_minutes:read", "insight_minutes:write"]}


def _doc(text):
    return {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}


@pytest.fixture
def actors(db):
    db.add_all([
        ArkUser(id=index, username=f"update-user-{index}", real_name=f"User {index}", password_hash="test", is_active=True)
        for index in range(1, 5)
    ])
    db.commit()
    return db


def _client(db, identity, router, prefix):
    app = FastAPI()
    app.include_router(router, prefix=prefix)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: identity
    return TestClient(app)


def _publish(db, library_id, title, text):
    document = knowledge_service.create_document(db, ADMIN, library_id, title=title, content=_doc(text))
    approval = knowledge_service.submit_document(db, ADMIN, document.id)
    knowledge_service.approve_request(db, ADMIN, approval.id)
    db.refresh(document)
    return document


def _staff_item(db, **values):
    item = KnowledgeUpdateItem(
        source_type="staff",
        title=values.get("title", "Synthetic staff item"),
        content=values.get("content", "Synthetic staff content"),
        status="open",
        created_by=1,
        created_at=datetime(2026, 12, 18, 0, 0, 0),
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def test_staff_submission_never_calls_ai_and_suggested_refs_follow_submitter_acl(db, actors, monkeypatch):
    public = knowledge_service.create_library(db, ADMIN, name="Public", category="company", visibility="all_readers")
    private = knowledge_service.create_library(db, ADMIN, name="Private", category="company", visibility="members")
    public_doc = _publish(db, public.id, "Public needle", "SyntheticNeedle public sample policy")
    _publish(db, private.id, "Private needle", "SyntheticNeedle private sample policy")
    chat = Mock(side_effect=AssertionError("staff text must not call AI"))
    monkeypatch.setattr("app.ai.service.chat", chat)

    item = update_item_service.submit_staff(
        db,
        READER,
        title="SyntheticNeedle question",
        content="Please clarify the SyntheticNeedle policy.",
        document_id=public_doc.id,
    )

    chat.assert_not_called()
    assert item["source_type"] == "staff"
    assert item["source_id"] is None
    assert item["document_id"] == public_doc.id
    assert 1 <= len(item["suggested_refs"]) <= 5
    assert {ref["document_id"] for ref in item["suggested_refs"]} == {public_doc.id}
    assert all(set(ref) == {"document_id", "section_index", "title"} for ref in item["suggested_refs"])
    stored = db.get(KnowledgeUpdateItem, item["id"])
    assert all(set(ref) == {"document_id", "section_index", "title"} for ref in stored.suggested_refs)


def test_update_item_serialization_filters_document_refs_by_viewer_acl(db, actors):
    public = knowledge_service.create_library(db, ADMIN, name="Public", category="company", visibility="all_readers")
    private = knowledge_service.create_library(db, ADMIN, name="Private", category="company", visibility="members")
    public_doc = _publish(db, public.id, "Public needle", "SyntheticNeedle public sample policy")
    private_doc = _publish(db, private.id, "Private needle", "SyntheticNeedle private sample policy")
    knowledge_service.replace_members(
        db,
        {"sub": "1", "roles": ["super_admin"], "permissions": []},
        private.id,
        [{"user_id": 3, "role": "viewer"}],
    )

    submitted = update_item_service.submit_staff(
        db,
        READER,
        title="SyntheticNeedle question",
        content="Please clarify the SyntheticNeedle policy.",
        document_id=private_doc.id,
    )
    assert private_doc.id in {ref["document_id"] for ref in submitted["suggested_refs"]}

    listed = update_item_service.list_items(db, ADMIN)
    assert listed["total"] == 1
    admin_item = listed["items"][0]
    assert admin_item["document_id"] is None
    assert public_doc.id in {ref["document_id"] for ref in admin_item["suggested_refs"]}
    assert private_doc.id not in {ref["document_id"] for ref in admin_item["suggested_refs"]}
    assert "Private needle" not in json.dumps(listed, ensure_ascii=False, default=str)
    assert "SyntheticNeedle private sample policy" not in json.dumps(listed, ensure_ascii=False, default=str)

    detail = update_item_service.get_item(db, ADMIN, submitted["id"])
    assert detail["document_id"] is None
    assert detail["suggested_refs"] == admin_item["suggested_refs"]
    assert "Private needle" not in json.dumps(detail, ensure_ascii=False, default=str)

    done = update_item_service.mark_done(db, ADMIN, submitted["id"])
    assert done["document_id"] is None
    assert private_doc.id not in {ref["document_id"] for ref in done["suggested_refs"]}

    db.query(KnowledgeDocument).filter_by(id=public_doc.id).update({"deleted_at": datetime(2026, 12, 18, 12, 0)})
    db.commit()
    after_delete = update_item_service.get_item(db, ADMIN, submitted["id"])
    assert public_doc.id not in {ref["document_id"] for ref in after_delete["suggested_refs"]}


def test_only_knowledge_admin_can_list_and_handle_update_items(db, actors):
    first = _staff_item(db, title="First")
    second = _staff_item(db, title="Second")
    identity = dict(READER)
    client = _client(db, identity, knowledge_router, "/api/knowledge")
    try:
        assert client.get("/api/knowledge/update-items").status_code == 403
        assert client.post(f"/api/knowledge/update-items/{first.id}/done", json={}).status_code == 403
        assert client.post(f"/api/knowledge/update-items/{first.id}/ignore", json={"handle_note": "no"}).status_code == 403

        identity.clear(); identity.update(ADMIN)
        listed = client.get("/api/knowledge/update-items")
        assert listed.status_code == 200
        assert listed.json()["data"]["total"] == 2
        assert client.post(f"/api/knowledge/update-items/{first.id}/ignore", json={"handle_note": ""}).status_code == 422
        ignored = client.post(f"/api/knowledge/update-items/{first.id}/ignore", json={"handle_note": "无需修改"})
        assert ignored.status_code == 200
        assert ignored.json()["data"]["status"] == "ignored"
        assert ignored.json()["data"]["handle_note"] == "无需修改"
        done = client.post(f"/api/knowledge/update-items/{second.id}/done", json={})
        assert done.status_code == 200
        assert done.json()["data"]["status"] == "done"
    finally:
        client.close()


def test_ignore_requires_reason_at_service_boundary(db, actors):
    item = _staff_item(db)
    with pytest.raises(KnowledgeError) as error:
        update_item_service.ignore_item(db, ADMIN, item.id, handle_note="   ")
    assert error.value.status_code == 422


def test_minutes_generation_is_retryable_and_source_idempotent(db, actors, monkeypatch):
    minutes = MeetingMinutes(
        meeting_date=datetime(2026, 12, 18).date(),
        title="Synthetic weekly",
        original_text="Synthetic decision text",
        status="published",
        uploaded_by=2,
    )
    db.add(minutes); db.commit(); db.refresh(minutes)
    payload = {"items": [
        {"title": "Decision one", "content": "First synthetic decision"},
        {"title": "Decision two", "content": "Second synthetic decision"},
    ]}
    chat = Mock(side_effect=[RuntimeError("synthetic failure"), {"content": json.dumps(payload)}])
    monkeypatch.setattr("app.ai.service.chat", chat)
    events = []
    real_existing = update_item_service._existing
    real_end_snapshot = update_item_service._end_read_snapshot

    def record_existing(db, source_type, source_id):
        events.append("existing")
        return real_existing(db, source_type, source_id)

    def record_end_snapshot(db):
        events.append("end_snapshot")
        return real_end_snapshot(db)

    monkeypatch.setattr(update_item_service, "_existing", record_existing)
    monkeypatch.setattr(update_item_service, "_end_read_snapshot", record_end_snapshot)

    with pytest.raises(UpdateGenerationError):
        update_item_service.generate_from_minutes(db, MINUTES_ADMIN, minutes.id)
    assert db.query(KnowledgeUpdateItem).count() == 0

    generated = update_item_service.generate_from_minutes(db, MINUTES_ADMIN, minutes.id)
    assert generated["created"] == 2
    assert db.query(KnowledgeUpdateItem).count() == 2

    chat.reset_mock()
    chat.side_effect = AssertionError("duplicate trigger must not call AI")
    repeated = update_item_service.generate_from_minutes(db, MINUTES_ADMIN, minutes.id)
    assert repeated["created"] == 0
    assert len(repeated["items"]) == 2
    # Failed attempt: one check. Successful attempt: check, end the extraction
    # snapshot before locking the source, re-check. Repeat trigger: one check.
    assert events == ["existing", "existing", "end_snapshot", "existing", "existing"]
    chat.assert_not_called()


def test_minutes_generation_allows_uploader_but_not_other_readers(db, actors, monkeypatch):
    minutes = MeetingMinutes(
        meeting_date=datetime(2026, 12, 18).date(),
        title="Synthetic uploader",
        original_text="Synthetic decision text",
        status="published",
        uploaded_by=2,
    )
    db.add(minutes); db.commit(); db.refresh(minutes)
    monkeypatch.setattr("app.ai.service.chat", Mock(return_value={"content": json.dumps({"items": [
        {"title": "Decision", "content": "Synthetic decision"},
    ]})}))
    with pytest.raises(ForbiddenError):
        update_item_service.generate_from_minutes(db, READER, minutes.id)
    assert update_item_service.generate_from_minutes(db, EDITOR, minutes.id)["created"] == 1


def _announcement_draft(db):
    config = announcement_service.initialize(db, ADMIN)
    db.add(KnowledgeLibraryMember(library_id=config.library_id, user_id=2, role="editor", created_by=1))
    db.commit()
    category = announcement_service.save_category(db, ADMIN, title="Synthetic notices")
    row = announcement_service.save_announcement(
        db,
        EDITOR,
        title="Synthetic announcement",
        content=_doc("Synthetic announcement body"),
        category_id=category.id,
        push_dingtalk=False,
    )
    announcement_service.submit(db, EDITOR, row.document_id)
    return row


def test_announcement_review_queues_update_after_commit(db, actors, monkeypatch, caplog):
    row = _announcement_draft(db)
    chat = Mock(return_value={"content": json.dumps({"items": [
        {"title": "Announcement point", "content": "Synthetic announcement point"},
    ]})})
    monkeypatch.setattr("app.ai.service.chat", chat)
    monkeypatch.setattr(update_item_service, "SessionLocal", sessionmaker(bind=db.get_bind()))
    client = _client(db, ADMIN, announcement_router, "/api/announcements")
    try:
        with caplog.at_level("WARNING"):
            response = client.post(f"/api/announcements/{row.document_id}/review", json={"approve": True})
        assert response.status_code == 200, response.text
        assert "_knowledge_update_source" not in response.json()["data"]
        db.expire_all()
        document = db.get(KnowledgeDocument, row.document_id)
        items = db.query(KnowledgeUpdateItem).filter_by(source_type="announcement", source_id=document.published_revision_id).all()
        assert len(items) == 1
        assert items[0].source_id == document.published_revision_id
        assert items[0].title == "Announcement point"
        assert chat.call_args.args[1] == "knowledge_update_extract"
        assert chat.call_args.kwargs["snapshot_mode"] == "metadata"
    finally:
        client.close()


def test_announcement_republication_uses_revision_id_and_stays_idempotent(db, actors, monkeypatch):
    row = _announcement_draft(db)
    chat = Mock(return_value={"content": json.dumps({"items": [
        {"title": "Announcement point", "content": "Synthetic announcement point"},
    ]})})
    monkeypatch.setattr("app.ai.service.chat", chat)
    events = []
    real_existing = update_item_service._existing
    real_end_snapshot = update_item_service._end_read_snapshot

    def record_existing(db, source_type, source_id):
        events.append("existing")
        return real_existing(db, source_type, source_id)

    def record_end_snapshot(db):
        events.append("end_snapshot")
        return real_end_snapshot(db)

    monkeypatch.setattr(update_item_service, "_existing", record_existing)
    monkeypatch.setattr(update_item_service, "_end_read_snapshot", record_end_snapshot)

    first_review = announcement_service.review(db, ADMIN, row.document_id, approve=True)
    first_source = first_review["_knowledge_update_source"]
    first_source.pop("identity")
    document = db.get(KnowledgeDocument, row.document_id)
    assert first_source["source_id"] == document.published_revision_id
    assert first_source["document_id"] == row.document_id
    assert len(update_item_service.generate_from_announcement(db, ADMIN, **first_source)) == 1
    assert len(update_item_service.generate_from_announcement(db, ADMIN, **first_source)) == 1
    assert db.query(KnowledgeUpdateItem).count() == 1

    current = announcement_service.detail(db, EDITOR, row.document_id, edit=True)
    announcement_service.save_announcement(
        db,
        EDITOR,
        document_id=row.document_id,
        base_revision_id=current["revision_id"],
        title="Synthetic announcement v2",
        content=_doc("Synthetic announcement body v2"),
        category_id=current["category_id"],
        push_dingtalk=False,
    )
    announcement_service.submit(db, EDITOR, row.document_id)
    second_review = announcement_service.review(db, ADMIN, row.document_id, approve=True)
    second_source = second_review["_knowledge_update_source"]
    second_source.pop("identity")
    db.refresh(document)
    assert second_source["source_id"] == document.published_revision_id
    assert second_source["source_id"] != first_source["source_id"]
    assert len(update_item_service.generate_from_announcement(db, ADMIN, **second_source)) == 1
    assert len(update_item_service.generate_from_announcement(db, ADMIN, **second_source)) == 1
    assert db.query(KnowledgeUpdateItem).count() == 2
    assert events == [
        "existing", "end_snapshot", "existing", "existing",
        "existing", "end_snapshot", "existing", "existing",
    ]
    assert chat.call_count == 2


def test_announcement_without_knowledge_points_creates_nothing_without_warning(db, actors, monkeypatch, caplog):
    row = _announcement_draft(db)
    document = db.get(KnowledgeDocument, row.document_id)
    chat = Mock(return_value={"content": json.dumps({"items": []})})
    monkeypatch.setattr("app.ai.service.chat", chat)
    caplog.clear()

    with caplog.at_level("WARNING"):
        created = update_item_service.generate_from_announcement(
            db,
            ADMIN,
            source_id=document.draft_revision_id,
            document_id=row.document_id,
            title="Synthetic holiday notice",
            text="Synthetic holiday schedule",
        )

    assert created == []
    assert db.query(KnowledgeUpdateItem).count() == 0
    assert not [record for record in caplog.records if record.levelname == "WARNING"]
    chat.assert_called_once()


def test_announcement_extraction_failure_does_not_block_publication_or_leave_rows(db, actors, monkeypatch, caplog, capsys):
    row = _announcement_draft(db)
    monkeypatch.setattr("app.ai.service.chat", Mock(side_effect=RuntimeError("synthetic AI failure")))
    monkeypatch.setattr(update_item_service, "SessionLocal", sessionmaker(bind=db.get_bind()))
    client = _client(db, ADMIN, announcement_router, "/api/announcements")
    try:
        with caplog.at_level("WARNING"):
            response = client.post(f"/api/announcements/{row.document_id}/review", json={"approve": True})
        assert response.status_code == 200, response.text
        db.expire_all()
        assert db.get(announcement_models.Announcement, row.document_id).published_at is not None
        assert db.query(KnowledgeUpdateItem).count() == 0
        assert "announcement task failed" in capsys.readouterr().out
        assert any("Announcement knowledge update task failed" in record.message for record in caplog.records)
    finally:
        client.close()


@pytest.mark.parametrize(
    ("utc_value", "expected"),
    [
        (datetime(2026, 12, 17, 15, 59, 59, tzinfo=timezone.utc), datetime(2026, 12, 17, 23, 59, 59)),
        (datetime(2026, 12, 17, 16, 0, 0, tzinfo=timezone.utc), datetime(2026, 12, 18, 0, 0, 0)),
    ],
)
def test_update_timestamps_use_beijing_on_non_utc8_host_across_midnight(db, actors, monkeypatch, utc_value, expected):
    from app.core import time as time_module

    real_datetime = datetime

    class FixedDateTime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            value = real_datetime(2026, 12, 17, utc_value.hour, utc_value.minute, utc_value.second, tzinfo=timezone.utc)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    previous_tz = os.environ.get("TZ")
    os.environ["TZ"] = "America/Los_Angeles"
    time.tzset()
    monkeypatch.setattr(time_module, "datetime", FixedDateTime)
    try:
        item = update_item_service.submit_staff(db, READER, title="Time", content="Synthetic time content")
        assert item["created_at"] == expected
        handled = update_item_service.mark_done(db, ADMIN, item["id"])
        assert handled["handled_at"] == expected
    finally:
        if previous_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous_tz
        time.tzset()
