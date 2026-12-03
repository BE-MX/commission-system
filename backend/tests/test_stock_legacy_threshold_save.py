from datetime import datetime
from decimal import Decimal
from unittest.mock import Mock

from sqlalchemy.orm import Session

from app.stock import safety_service


def test_legacy_threshold_upsert_leaves_parameters_to_the_saved_row_or_db_defaults(monkeypatch):
    monkeypatch.setattr(safety_service.settings, "TRANSACTION_MODE", "legacy")
    db = Mock(spec=Session)
    db.execute.return_value.mappings.return_value.first.return_value = {
        "updated_at": datetime(2026, 11, 20, 9),
    }
    result = safety_service.save_safety_stock(db, [
        {"product_id": 101, "safety_stock": 42, "updated_at": "2026-11-20T09:00:00"},
        {"product_id": 102, "safety_stock": 53},
    ], "manual", 1)

    assert result == {"saved": [101, 102], "failed": []}
    writes = [call for call in db.execute.call_args_list if "INSERT INTO ark_safety_stock" in str(call.args[0])]
    assert [(call.args[1]["product_id"], call.args[1]["safety_stock"]) for call in writes] == [(101, 42), (102, 53)]
    for call in writes:
        sql = str(call.args[0])
        assert "ON DUPLICATE KEY UPDATE" in sql
        assert "lead_time_days" not in sql
        assert "safety_factor" not in sql
    db.commit.assert_called_once()


def test_legacy_threshold_conflict_requires_reviewing_the_latest_values(monkeypatch):
    monkeypatch.setattr(safety_service.settings, "TRANSACTION_MODE", "legacy")
    db = Mock(spec=Session)
    db.execute.return_value.mappings.return_value.first.return_value = {
        "updated_at": datetime(2026, 11, 21, 9),
    }

    result = safety_service.save_safety_stock(db, [
        {"product_id": 101, "safety_stock": 42, "updated_at": "2026-11-20T09:00:00"},
    ], "manual", 1)

    assert result["saved"] == []
    assert "刷新列表后重新填写" in result["failed"][0]["reason"]
    db.execute.assert_called_once()


def test_legacy_mixed_save_updates_parameters_only_for_ai_rows(monkeypatch):
    monkeypatch.setattr(safety_service.settings, "TRANSACTION_MODE", "legacy")
    db = Mock(spec=Session)
    result = safety_service.save_safety_stock(db, [
        {"product_id": 101, "safety_stock": 38, "ai_trial": {
            "lead_time_days": 18, "safety_factor": Decimal("2.25"), "source": "tft",
        }},
        {"product_id": 102, "safety_stock": 53},
    ], "manual", 1)

    assert result == {"saved": [101, 102], "failed": []}
    ai, manual = [call.args for call in db.execute.call_args_list if "INSERT INTO ark_safety_stock" in str(call.args[0])]
    assert "lead_time_days = VALUES(lead_time_days)" in str(ai[0])
    assert "safety_factor = VALUES(safety_factor)" in str(ai[0])
    assert (ai[1]["lead_time_days"], ai[1]["safety_factor"], ai[1]["source"]) == (18, Decimal("2.25"), 2)
    assert "lead_time_days" not in str(manual[0]) and "safety_factor" not in str(manual[0])
    assert manual[1]["source"] == 0
