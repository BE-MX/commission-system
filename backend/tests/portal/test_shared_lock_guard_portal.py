from io import BytesIO

from PIL import Image
from sqlalchemy import select

from app.auth.models import ArkRole, ArkRolePermission
from app.auth.service import seed_role_permissions
from app.portal import contact_image_service
from app.portal.identity_models import AuthorityBarrier
from test_employee_authorization import authorization_db, binding_db  # noqa: F401
from test_site_service import auth_context, configured, managed, portal_metadata  # noqa: F401
from tests.shared_lock_guard import SIMULATED_SQL_MS, monitor_shared_locks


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
    assert set(db.scalars(select(ArkRolePermission.permission_id).filter_by(role_id=role_id))) == before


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
