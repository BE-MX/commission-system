"""Live employee authorization and permission seed use real auth model queries."""
import pytest
from sqlalchemy import event, select

from test_access_policy import binding_db
from app.auth.models import ArkRole, ArkPermission, ArkUserRole, ArkRolePermission
from app.auth.service import seed_role_permissions
from app.portal.access_policy import employee_principal
from app.portal.errors import PortalError


@pytest.fixture
def authorization_db(binding_db):
    db, _, metadata = binding_db
    from app.portal.identity_models import AuthorityBarrier

    for model in (ArkRole, ArkPermission, ArkUserRole, ArkRolePermission, AuthorityBarrier):
        if model.__tablename__ not in metadata.tables:
            model.__table__.to_metadata(metadata)
    metadata.create_all(db.get_bind(), checkfirst=True)
    role = ArkRole(id=1, name="sales", label="Sales")
    permission = ArkPermission(id=1, code="portal_access:admin", module="portal_access",
                               action="admin", label="Portal", kind="action", is_legacy=False, sort=10)
    # seed_role_permissions acquires the migrated authority barrier first.
    db.add_all([role, permission, AuthorityBarrier(code="authority")])
    db.flush()
    db.add_all([ArkUserRole(user_id=1, role_id=1), ArkRolePermission(role_id=1, permission_id=1)])
    db.commit()
    return db


def test_live_employee_permission_revocation(authorization_db):
    db = authorization_db
    assert employee_principal(db, 1, "portal_access:admin")["id"] == 1
    db.execute(ArkRolePermission.__table__.delete().where(ArkRolePermission.role_id == 1))
    db.commit()
    with pytest.raises(PortalError) as error:
        employee_principal(db, 1, "portal_access:admin")
    assert error.value.status == 403


def test_super_admin_bypass_disappears_when_role_removed(authorization_db):
    db = authorization_db
    role = db.get(ArkRole, 1)
    role.name = "super_admin"
    db.commit()
    assert employee_principal(db, 1, "portal_site:admin")["roles"] == ["super_admin"]
    role.name = "sales"
    db.commit()
    with pytest.raises(PortalError):
        employee_principal(db, 1, "portal_site:admin")


def test_portal_permission_seed_is_repeatable_and_preserves_kind(authorization_db):
    db = authorization_db
    seed_role_permissions(db)
    seed_role_permissions(db)
    rows = db.scalars(select(ArkPermission).where(ArkPermission.code.like("portal_%"))).all()
    assert len(rows) == 8
    assert {row.code: row.kind for row in rows} == {
        "portal_order:read": "action", "portal_order:write": "action", "portal_order:read_all": "data",
        "portal_access:read": "action", "portal_access:admin": "action",
        "portal_mapping:read": "action", "portal_mapping:write": "action", "portal_site:admin": "action"}


def test_admin_seed_repairs_missing_grants_without_per_permission_reads(authorization_db):
    db = authorization_db
    admin = ArkRole(name="admin", label="Admin")
    db.add(admin)
    db.commit()
    seed_role_permissions(db)

    def grant_codes():
        return set(db.scalars(select(ArkPermission.code).join(ArkRolePermission)
            .where(ArkRolePermission.role_id == admin.id)))

    expected = grant_codes()
    assert "portal_order:write" in expected
    assert "invoice:delete" not in expected
    repair = db.scalar(select(ArkPermission.id).where(ArkPermission.code == "portal_order:write"))
    manual = db.scalar(select(ArkPermission.id).where(ArkPermission.code == "invoice:delete"))
    db.delete(db.get(ArkRolePermission, (admin.id, repair)))
    db.add(ArkRolePermission(role_id=admin.id, permission_id=manual))
    db.commit()

    reads = []
    def count_permission_reads(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("SELECT") and ("ark_role_permissions" in statement or "ark_permissions" in statement):
            reads.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count_permission_reads)
    try:
        seed_role_permissions(db)
    finally:
        event.remove(engine, "before_cursor_execute", count_permission_reads)
    assert grant_codes() == expected | {"invoice:delete"}
    assert len(reads) <= 2, f"{len(reads)} permission reads while holding the order review lock"
