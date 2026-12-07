from io import BytesIO

from PIL import Image
import pytest
from sqlalchemy import select

from app.auth.models import ArkRole, ArkRolePermission
from app.auth.service import seed_role_permissions
from app.portal import contact_image_service
from app.portal.identity_models import AuthorityBarrier
from test_employee_authorization import authorization_db, binding_db  # noqa: F401
from test_site_service import auth_context, configured, managed, portal_metadata  # noqa: F401
from tests.shared_lock_guard import SIMULATED_SQL_MS, monitor_shared_locks


pytestmark = pytest.mark.shared_lock_probe


def test_repeat_permission_seed_keeps_review_lock_short(authorization_db, monkeypatch, record_property):
    db = authorization_db
    role = ArkRole(name="admin", label="Admin")
    db.add(role)
    db.commit()
    seed_role_permissions(db)
    role_id = role.id
    before = set(db.scalars(select(ArkRolePermission.permission_id).filter_by(role_id=role_id)))
    assert before
    db.commit()
    table = AuthorityBarrier.__tablename__
    with monitor_shared_locks(db, monkeypatch, table, sql_latency_ms=SIMULATED_SQL_MS) as guard:
        seed_role_permissions(db)
    record_property("review_lock_ms", round(guard.completed_ms[table], 2))
    record_property("review_simulated_sql_ms", guard.completed_simulated_ms[table])
    assert set(db.scalars(select(ArkRolePermission.permission_id).filter_by(role_id=role_id))) == before


def test_first_permission_seed_debt_is_reproducible(authorization_db, monkeypatch, record_property):
    from tests.shared_lock_guard import DEBT_PATH
    import json

    db = authorization_db
    db.add(ArkRole(name="admin", label="Admin"))
    db.commit()
    table = AuthorityBarrier.__tablename__
    debt = json.loads(DEBT_PATH.read_text(encoding="utf-8"))
    if "permission_first_seed" in debt:
        with pytest.raises(AssertionError, match=r"auth_barriers: shared lock held .*limit 500 ms; simulated SQL"):
            with monitor_shared_locks(db, monkeypatch, table, sql_latency_ms=SIMULATED_SQL_MS) as guard:
                seed_role_permissions(db)
        ceiling = debt["permission_first_seed"]["max_simulated_ms"]
        assert guard.completed_simulated_ms[table] <= ceiling, (
            f"First startup lock debt grew beyond {ceiling} ms of simulated SQL. Batch permission inserts."
        )
    else:
        with monitor_shared_locks(db, monkeypatch, table, sql_latency_ms=SIMULATED_SQL_MS) as guard:
            seed_role_permissions(db)
    record_property("first_seed_lock_ms", round(guard.completed_ms[table], 2))
    record_property("first_seed_simulated_sql_ms", guard.completed_simulated_ms[table])


def test_contact_image_reencodes_between_authority_transactions(configured, monkeypatch):
    screenshot = BytesIO()
    Image.new("RGB", (32, 32)).save(screenshot, format="PNG")
    screenshot.seek(0)
    table = AuthorityBarrier.__tablename__
    with monitor_shared_locks(configured.db, monkeypatch, table, sql_latency_ms=SIMULATED_SQL_MS) as guard:
        image = contact_image_service.upload(configured.db, 1, "whatsapp", screenshot)
    assert image["width"] == image["height"] == 32
    assert guard.image_operations > 0
    assert table in guard.completed_ms
