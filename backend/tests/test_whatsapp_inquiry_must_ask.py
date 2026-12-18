"""KH-13 checklist injection, tolerant progress parsing, and safety regressions."""

import json

import pytest

from app.bootstrap.seed_knowledge_hub import seed_knowledge_hub_dicts_in_db
from app.knowledge.models import KnowledgeLibraryMember
from app.system.models import SysDict
from app.whatsapp_translation import reply_rewrite, reply_service, reply_state
from app.whatsapp_translation.inquiry_must_ask import MUST_ASK_DICT_TYPE
from app.whatsapp_translation.reply_direct import AUTO_RULES, RULES
from tests.reply_support import mock_model, output, request, seed_reply


@pytest.fixture(autouse=True)
def clear_cache():
    reply_state.reply_cache.clear()
    reply_rewrite._cache.clear()
    yield
    reply_state.reply_cache.clear()
    reply_rewrite._cache.clear()


@pytest.fixture
def setup_reply(db, monkeypatch):
    return seed_reply(db, monkeypatch)


def _add_item(db, code, label, sort, *, active=True, remark="Synthetic collection criterion"):
    db.add(SysDict(type=MUST_ASK_DICT_TYPE, code=code, label=label, sort=sort,
                   is_active=active, remark=remark))


def _statuses(result):
    return [item.status for item in result.must_ask.items]


def test_empty_checklist_keeps_user_payload_and_progress_empty(db, setup_reply, monkeypatch):
    calls = mock_model(monkeypatch)
    result = reply_service.suggest_reply(db, setup_reply[0], request())
    payload = json.loads(calls[0]["messages"][1]["content"])
    assert set(payload) == {"conversation", "sources", "memory_schema"}
    assert "must_ask_items" not in payload
    assert result.must_ask is None
    assert result.model_dump(mode="json")["must_ask"] is None


def test_active_checklist_is_injected_in_sort_order_without_prompt_constants(db, setup_reply, monkeypatch):
    _add_item(db, "alpha", "SYNTHETIC_ALPHA_MUST_ASK", 20, remark="Alpha criterion")
    _add_item(db, "beta", "SYNTHETIC_BETA_MUST_ASK", 10, remark="Beta criterion")
    _add_item(db, "inactive", "SYNTHETIC_INACTIVE_MUST_ASK", 1, active=False)
    db.commit()
    calls = mock_model(monkeypatch)
    reply_service.suggest_reply(db, setup_reply[0], request())
    payload = json.loads(calls[0]["messages"][1]["content"])
    assert payload["must_ask_items"] == [
        {"key": "beta", "label": "SYNTHETIC_BETA_MUST_ASK", "sort": 10, "collected_when": "Beta criterion"},
        {"key": "alpha", "label": "SYNTHETIC_ALPHA_MUST_ASK", "sort": 20, "collected_when": "Alpha criterion"},
    ]
    system = calls[0]["messages"][0]["content"]
    for label in ("SYNTHETIC_ALPHA_MUST_ASK", "SYNTHETIC_BETA_MUST_ASK", "SYNTHETIC_INACTIVE_MUST_ASK"):
        assert label not in system
        assert label not in RULES + AUTO_RULES


_MISSING = object()


@pytest.mark.parametrize("reported,expected_statuses,expected_next", [
    ({"collected": ["alpha", "unknown"], "declined": ["beta", "ghost"]},
     ["collected", "declined"], None),
    ({"collected": ["unknown"], "declined": []}, ["pending", "pending"], "alpha"),
    (_MISSING, ["pending", "pending"], "alpha"),
    (None, ["pending", "pending"], "alpha"),
    ([], ["pending", "pending"], "alpha"),
    ({"collected": "alpha", "declined": []}, ["pending", "pending"], "alpha"),
    ({"collected": ["alpha"]}, ["collected", "pending"], "beta"),
    ({"collected": [1], "declined": []}, ["pending", "pending"], "alpha"),
])
def test_model_progress_is_tolerant_and_unknown_keys_are_discarded(
    db, setup_reply, monkeypatch, reported, expected_statuses, expected_next,
):
    _add_item(db, "alpha", "Alpha", 10)
    _add_item(db, "beta", "Beta", 20)
    db.commit()
    fields = {} if reported is _MISSING else {"must_ask": reported}
    mock_model(monkeypatch, generator=output(**fields))
    result = reply_service.suggest_reply(db, setup_reply[0], request())
    assert result.status == "ready"
    assert _statuses(result) == expected_statuses
    assert result.must_ask.next_key == expected_next
    assert [item.key for item in result.must_ask.items] == ["alpha", "beta"]


def test_next_key_skips_collected_and_declined_then_becomes_null(db, setup_reply, monkeypatch):
    _add_item(db, "alpha", "Alpha", 10)
    _add_item(db, "beta", "Beta", 20)
    _add_item(db, "gamma", "Gamma", 30)
    db.commit()
    mock_model(monkeypatch, generator=output(must_ask={"collected": ["beta"], "declined": ["alpha"]}))
    result = reply_service.suggest_reply(db, setup_reply[0], request())
    assert _statuses(result) == ["declined", "collected", "pending"]
    assert result.must_ask.next_key == "gamma"

    reply_state.reply_cache.clear()
    mock_model(monkeypatch, generator=output(must_ask={"collected": ["alpha", "gamma"], "declined": ["beta"]}))
    result = reply_service.suggest_reply(db, setup_reply[0], request())
    assert _statuses(result) == ["collected", "declined", "collected"]
    assert result.must_ask.next_key is None


@pytest.mark.parametrize("mode", ["draft", "auto"])
def test_progress_is_returned_in_manual_and_auto_modes(db, setup_reply, monkeypatch, mode):
    _add_item(db, "alpha", "Alpha", 10)
    db.commit()
    fields = {"must_ask": {"collected": [], "declined": []}}
    if mode == "auto":
        fields.update(auto_action="reply", reply_segments=[output()["reply_text"]])
    mock_model(monkeypatch, generator=output(**fields))
    result = reply_service.suggest_reply(db, setup_reply[0], request(mode=mode))
    assert result.must_ask.next_key == "alpha"
    assert _statuses(result) == ["pending"]


def test_checklist_does_not_bypass_knowledge_unavailable_handoff(db, setup_reply, monkeypatch):
    identity, _, library, _, _, _ = setup_reply
    _add_item(db, "alpha", "Alpha", 10)
    db.query(KnowledgeLibraryMember).filter_by(library_id=library.id).delete()
    db.commit()
    draft = output()["reply_text"]
    mock_model(monkeypatch, generator=output(
        reply_text=draft, auto_action="reply", reply_segments=[draft],
        must_ask={"collected": ["alpha"], "declined": []},
    ))
    result = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert result.auto_action == "handoff"
    assert result.reply_segments == []
    assert "knowledge_unavailable" in result.risk_flags
    assert _statuses(result) == ["collected"]


def test_checklist_does_not_bypass_unverified_price_handoff(db, setup_reply, monkeypatch):
    _add_item(db, "alpha", "Alpha", 10)
    db.commit()
    mock_model(monkeypatch, generator=output(
        reply_text="It costs $100.", auto_action="reply", reply_segments=["It costs $100."],
        must_ask={"collected": [], "declined": ["alpha"]},
    ))
    result = reply_service.suggest_reply(db, setup_reply[0], request(mode="auto"))
    assert result.auto_action == "handoff"
    assert result.reply_segments == []
    assert "price_unverified" in result.risk_flags
    assert _statuses(result) == ["declined"]


def test_seed_adds_one_inactive_example_only_when_type_is_missing(db):
    assert seed_knowledge_hub_dicts_in_db(db) > 0
    db.commit()
    rows = db.query(SysDict).filter_by(type=MUST_ASK_DICT_TYPE).all()
    assert len(rows) == 1
    assert rows[0].is_active is False
    assert "示例" in rows[0].label and "管理员" in rows[0].label
    assert rows[0].remark
    rows[0].label = "管理员自定义项"
    db.commit()
    assert seed_knowledge_hub_dicts_in_db(db) == 0
    db.refresh(rows[0])
    assert rows[0].label == "管理员自定义项"


def test_seed_does_not_add_example_to_an_existing_admin_type(db):
    db.add(SysDict(type=MUST_ASK_DICT_TYPE, code="custom", label="管理员必问项",
                   sort=1, is_active=True, remark="管理员判定"))
    db.commit()
    seed_knowledge_hub_dicts_in_db(db)
    db.commit()
    rows = db.query(SysDict).filter_by(type=MUST_ASK_DICT_TYPE).all()
    assert [(row.code, row.label) for row in rows] == [("custom", "管理员必问项")]


@pytest.mark.parametrize("label", ["   ", "\ufeff", ""])
def test_blank_admin_label_is_skipped_instead_of_failing_every_reply(db, setup_reply, monkeypatch, label):
    _add_item(db, "blank", label, 5)
    _add_item(db, "alpha", "Alpha", 10)
    db.commit()
    mock_model(monkeypatch, generator=output(must_ask={"collected": [], "declined": []}))
    result = reply_service.suggest_reply(db, setup_reply[0], request())
    assert result.status == "ready"
    assert [item.key for item in result.must_ask.items] == ["alpha"]


def test_checklist_edits_change_the_reply_configuration_signature(db, setup_reply):
    settings = reply_service.get_settings()
    _add_item(db, "alpha", "Alpha", 10)
    db.commit()
    before = reply_service._configuration_signature(settings, "v", db=db)
    row = db.query(SysDict).filter(SysDict.type == MUST_ASK_DICT_TYPE, SysDict.code == "alpha").one()
    row.remark = "Changed criterion"
    db.commit()
    assert reply_service._configuration_signature(settings, "v", db=db) != before
    row.is_active = False
    db.commit()
    assert reply_service._configuration_signature(settings, "v", db=db) != before


def test_codes_that_collapse_after_cleaning_keep_separate_progress(db, setup_reply, monkeypatch):
    _add_item(db, "size", "Size", 10)
    _add_item(db, "\ufeffsize", "Other size", 20)
    db.commit()
    mock_model(monkeypatch, generator=output(must_ask={"collected": ["size"], "declined": []}))
    result = reply_service.suggest_reply(db, setup_reply[0], request())
    keys = [item.key for item in result.must_ask.items]
    assert keys[0] == "size" and keys[1] != "size" and len(set(keys)) == 2
    assert _statuses(result) == ["collected", "pending"]
    assert result.must_ask.next_key == keys[1]
