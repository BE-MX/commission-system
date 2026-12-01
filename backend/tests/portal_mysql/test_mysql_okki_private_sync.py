"""Owned MySQL coverage for the scheduled mirror-to-Ark source boundary."""

from sqlalchemy import Column, MetaData, Table, UniqueConstraint, event, select, text
from sqlalchemy.orm import sessionmaker

from app.auth.models import ArkRole, ArkUser, ArkUserExternalBinding
from app.core.database import Base
from app.core.time import beijing_now
from app.customer.models import CustomerAccount, CustomerAssignment, CustomerExternalIdentity
from app.customer.okki_private_sync import sync_private_customers
from app.customer.projection_okki import OKKI_MIRROR_ACCOUNT_KEY
from app.portal.models import AuthorityBarrier, CustomerAccess, Site
from app.portal.onboarding_service import customer_query


def test_private_mirror_reconciliation_uses_real_mysql_and_invalidates_old_portal_access(mysql_engine, monkeypatch):
    # A DATETIME(0) column can round the write into the next second. Verify
    # portal visibility before that second begins, regardless of test timing.
    assignment_now = beijing_now().replace(microsecond=990000)
    for module in ("app.customer.workflow_service", "app.customer.okki_private_sync", "app.portal.onboarding_service"):
        monkeypatch.setattr(module + ".beijing_now", lambda: assignment_now)
    # Test the application against real MySQL JSON, transactions and generated
    # uniqueness. This slice omits foreign keys to unrelated historical domains.
    metadata = MetaData()
    auth = {"ark_users", "ark_roles", "ark_permissions", "ark_user_roles",
            "ark_role_permissions", "ark_user_external_bindings"}
    for name, model in Base.metadata.tables.items():
        if name in auth or name.startswith(("ark_customer_", "ark_order_portal_", "ark_sales_")):
            columns = [Column(col.name, col.type, primary_key=col.primary_key, nullable=col.nullable,
                              autoincrement=col.autoincrement, unique=col.unique) for col in model.columns]
            constraints = [UniqueConstraint(*(col.name for col in item.columns)) for item in model.constraints
                           if isinstance(item, UniqueConstraint) and len(item.columns) > 1]
            Table(name, metadata, *columns, *constraints)
    metadata.create_all(mysql_engine)
    factory = sessionmaker(bind=mysql_engine, autoflush=False)
    with factory.begin() as db:
        db.execute(text("""
            ALTER TABLE ark_customer_assignments MODIFY COLUMN active_primary_slot TINYINT
            GENERATED ALWAYS AS (CASE WHEN assignment_role = 'primary' AND assignment_status = 'active'
                                      THEN 1 END) STORED
        """))
        db.execute(text("CREATE DATABASE lsordertest"))
        db.execute(text("""
            CREATE TABLE lsordertest.customer_info (
                company_id BIGINT PRIMARY KEY,
                company_name VARCHAR(256),
                owner_user_ids JSON,
                update_time DATETIME,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            )
        """))
        db.add(AuthorityBarrier(code="authority", version=1))
        salesperson = ArkRole(name="salesperson", label="Sales")
        for user_id, external_id in ((7, "71"), (8, "81")):
            db.add(ArkUser(id=user_id, username=f"sales{user_id}", real_name=f"Sales {user_id}",
                           password_hash="fixture", roles=[salesperson]))
            db.add(ArkUserExternalBinding(provider="okki", ark_user_id=user_id, external_account_id=external_id,
                                          binding_status="active"))
        db.execute(text("""
            INSERT INTO lsordertest.customer_info VALUES
            (2201, 'Below Hair Studio', '[71]', '2026-12-01 12:00:00', '2026-12-01 12:00:00'),
            (2202, 'Public Company', '[]', '2026-12-01 12:00:00', '2026-12-01 12:00:00')
        """))

    assert sync_private_customers(factory)["created"] == 1
    with factory.begin() as db:
        customer, assignment, _ = db.execute(customer_query({"id": 7, "roles": ["salesperson"]})).one()
        old_assignment = assignment.id
        site = Site(code="isolated", name="Isolated", allowed_origin="https://isolated.invalid")
        db.add(site)
        db.flush()
        identity = db.scalar(select(CustomerExternalIdentity).where(CustomerExternalIdentity.customer_id == customer.id))
        db.add(CustomerAccess(site_id=site.id, customer_id=customer.id, okki_namespace=OKKI_MIRROR_ACCOUNT_KEY,
                              okki_company_id="2201", external_identity_id=identity.id, assignment_id=assignment.id,
                              sales_user_id=7, status="enabled", binding_fingerprint="test"))
        db.execute(text("""
            UPDATE lsordertest.customer_info
            SET company_name='Below Hair Salon', owner_user_ids='[81]', updated_at='2026-12-01 12:01:00'
            WHERE company_id=2201
        """))

    assert sync_private_customers(factory)["transferred"] == 1
    assert sync_private_customers(factory)["unchanged"] == 1
    with factory.begin() as db:
        customer, assignment, _ = db.execute(customer_query({"id": 8, "roles": ["salesperson"]})).one()
        assert customer.display_name == "Below Hair Salon"
        assert db.get(CustomerAssignment, old_assignment).assignment_status == "ended"
        access = db.scalar(select(CustomerAccess))
        assert (access.status, access.auth_version) == ("review_required", 2)
        assert db.execute(customer_query({"id": 7, "roles": ["salesperson"]})).all() == []
        db.execute(text("""
            UPDATE lsordertest.customer_info SET owner_user_ids='[]', updated_at='2026-12-01 12:02:00'
            WHERE company_id=2201
        """))

    assert sync_private_customers(factory)["released"] == 1
    with factory() as db:
        assert db.scalar(select(CustomerAccount.display_name)) == "Below Hair Salon"
        assert db.execute(customer_query({"id": 8, "roles": ["salesperson"]})).all() == []


    with factory.begin() as db:
        db.execute(text("""
            INSERT INTO lsordertest.customer_info VALUES
            (2203, 'Concurrent Customer', '[71]', '2026-12-01 12:00:00', '2026-12-01 12:00:00')
        """))
    changed = False

    def change_company_after_first_read(conn, cursor, statement, params, context, executemany):
        nonlocal changed
        if changed or "WHERE company_id =" not in statement or str(params.get("company_id")) != "2203":
            return
        changed = True
        with mysql_engine.begin() as mirror:
            mirror.execute(text("""
                UPDATE lsordertest.customer_info SET owner_user_ids='[81]', updated_at='2026-12-01 12:01:00'
                WHERE company_id=2203
            """))

    event.listen(mysql_engine, "after_cursor_execute", change_company_after_first_read)
    try:
        assert sync_private_customers(factory)["workflow_review"] == 1
    finally:
        event.remove(mysql_engine, "after_cursor_execute", change_company_after_first_read)
    assert changed
    with factory() as db:
        assert db.scalar(select(CustomerAccount.id).where(CustomerAccount.display_name == "Concurrent Customer")) is None
    assert sync_private_customers(factory)["created"] == 1
    with factory() as db:
        customer, _, _ = db.execute(customer_query({"id": 8, "roles": ["salesperson"]})).one()
        assert customer.display_name == "Concurrent Customer"
