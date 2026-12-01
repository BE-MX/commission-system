import json
from datetime import datetime, timedelta

import pytest

from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.auth.models import ArkRole, ArkUser, ArkUserExternalBinding
from app.customer import okki_private_sync
from app.customer.models import (CustomerAccount, CustomerAssignment,
    CustomerExternalIdentity, CustomerSourceRecord)
from app.customer.okki_private_sync import sync_private_customers
from app.customer.projection_okki import OKKI_MIRROR_ACCOUNT_KEY, project_okki_customer
from app.customer.workflow_service import (OKKI_MIRROR_ASSIGNMENT_SOURCE, CustomerWorkflowConflict,
    assign_customer, end_okki_mirror_primary_assignment, transfer_primary_owner)
from app.portal.onboarding_service import customer_query


def _seed(engine):
    factory = sessionmaker(bind=engine)
    with factory.begin() as db:
        db.execute(text("ALTER TABLE lsordertest.customer_info ADD COLUMN update_time DATETIME"))
        db.execute(text("ALTER TABLE lsordertest.customer_info ADD COLUMN updated_at DATETIME"))
        salesperson = ArkRole(name="salesperson", label="Sales")
        admin = ArkRole(name="super_admin", label="Administrator")
        db.add(ArkUser(id=1, username="admin", real_name="Administrator", password_hash="test", roles=[admin]))
        for user_id, external_id in ((7, "71"), (8, "81"), (9, "91")):
            db.add(ArkUser(id=user_id, username=f"sales{user_id}", real_name=f"Sales {user_id}",
                           password_hash="test", is_active=True, roles=[salesperson]))
            db.add(ArkUserExternalBinding(provider="okki", ark_user_id=user_id,
                                          external_account_id=external_id, binding_status="active"))
    return factory


def _source(factory, company, name, owners, *, revision=None):
    with factory.begin() as db:
        if revision is None:
            prior = db.scalar(text("SELECT updated_at FROM lsordertest.customer_info WHERE company_id=:company"),
                              {"company": company})
            revision = datetime.fromisoformat(prior) + timedelta(minutes=1) if prior else datetime(2026, 12, 1, 12)
        db.execute(text("DELETE FROM lsordertest.customer_info WHERE company_id=:company"), {"company": company})
        db.execute(text("""
            INSERT INTO lsordertest.customer_info (company_id, company_name, owner_user_ids, update_time, updated_at)
            VALUES (:company, :name, :owners, :revision, :revision)
        """), {"company": company, "name": name, "owners": json.dumps(owners) if owners is not None else None,
               "revision": revision.isoformat(sep=" ")})


def _primary(db, customer_id):
    return db.scalar(select(CustomerAssignment).where(CustomerAssignment.customer_id == customer_id,
        CustomerAssignment.assignment_role == "primary", CustomerAssignment.assignment_status == "active",
        CustomerAssignment.effective_to.is_(None)))


def test_existing_and_new_private_customers_become_portal_searchable_once(engine):
    factory = _seed(engine)
    _source(factory, "2201", "Below Hair Studio", [71])
    _source(factory, "2202", "Public Company", [])
    first = sync_private_customers(factory)
    assert first["created"] == 1
    with factory() as db:
        rows = db.execute(customer_query({"id": 7, "roles": ["salesperson"]})).all()
        (customer, assignment, _), = rows
        assert customer.display_name == "Below Hair Studio"
        customer_id, assignment_id = customer.id, assignment.id
        identity = db.scalar(select(CustomerExternalIdentity))
        assert (identity.normalized_value, identity.verification_status) == ("2201", "verified")
    _source(factory, "2203", "New Private Customer", ["81"])
    second = sync_private_customers(factory)
    assert second["created"] == 1
    with factory() as db:
        assert _primary(db, customer_id).id == assignment_id
        assert set(db.scalars(select(CustomerAccount.display_name))) == {"Below Hair Studio", "New Private Customer"}


def test_managed_name_owner_transfer_and_verified_public_release(engine):
    factory = _seed(engine)
    _source(factory, "2201", "Below Hair Studio", [71])
    sync_private_customers(factory)
    _source(factory, "2201", "Below Hair Salon", [81])
    sync_private_customers(factory)
    with factory() as db:
        customer = db.scalar(select(CustomerAccount))
        customer_id = customer.id
        assert customer.display_name == "Below Hair Salon"
        assert _primary(db, customer_id).user_id == 8
        assert db.execute(customer_query({"id": 7, "roles": ["salesperson"]})).all() == []
    _source(factory, "2201", "Below Hair Salon", [])
    sync_private_customers(factory)
    with factory() as db:
        assert _primary(db, customer_id) is None
        assert db.get(CustomerAccount, customer_id).record_status == "active"
        assert db.scalar(select(CustomerExternalIdentity)).normalized_value == "2201"


def test_unclear_source_or_manual_primary_cannot_grant_another_employee_access(engine):
    factory = _seed(engine)
    _source(factory, "2201", "Below Hair Studio", [71])
    _source(factory, "2202", "Shared Company", [71, 81])
    _source(factory, "2203", "Unknown Owner", [777])
    _source(factory, "2204", "Malformed Owner", [True])
    sync_private_customers(factory)
    with factory.begin() as db:
        customer = db.scalar(select(CustomerAccount))
        customer_id = customer.id
        transfer_primary_owner(db, customer_id=customer_id, new_user_id=9, operated_by=1,
                               change_reason="Manual assignment")
        customer.display_name = "Reviewed name"
        customer.canonical_company_name = "Reviewed name"
    _source(factory, "2201", "New Mirror Name", [81])
    sync_private_customers(factory)
    with factory() as db:
        assert _primary(db, customer_id).user_id == 9
        assert db.get(CustomerAccount, customer_id).display_name == "Reviewed name"
        assert db.execute(customer_query({"id": 8, "roles": ["salesperson"]})).all() == []
    _source(factory, "2201", "New Mirror Name", None)
    sync_private_customers(factory)
    with factory() as db:
        assert _primary(db, customer_id).user_id == 9


def test_stale_and_unknown_mirror_states_preserve_the_newer_primary(engine):
    factory = _seed(engine)
    _source(factory, "2201", "Below Hair Studio", [71])
    sync_private_customers(factory)
    _source(factory, "2201", "Below Hair Studio", [81])
    assert sync_private_customers(factory)["transferred"] == 1
    _source(factory, "2201", "Below Hair Studio", [], revision=datetime(2026, 12, 1, 12))
    assert sync_private_customers(factory)["source_version_review"] == 1
    _source(factory, "2201", "Below Hair Studio", None)
    assert sync_private_customers(factory)["unknown_source"] == 1
    with factory.begin() as db:
        db.execute(text("DELETE FROM lsordertest.customer_info"))
    assert sync_private_customers(factory)["missing_source"] == 1
    with factory() as db:
        customer = db.scalar(select(CustomerAccount))
        assert _primary(db, customer.id).user_id == 8


def test_automatic_workflow_cannot_end_a_manual_primary(engine):
    factory = _seed(engine)
    _source(factory, "2201", "Below Hair Studio", [71])
    sync_private_customers(factory)
    with factory.begin() as db:
        customer_id = db.scalar(select(CustomerAccount.id))
        manual = transfer_primary_owner(db, customer_id=customer_id, new_user_id=9,
                                        operated_by=1, change_reason="Manual assignment")
        expected_id = manual.id
    with factory.begin() as db:
        with pytest.raises(CustomerWorkflowConflict):
            end_okki_mirror_primary_assignment(db, customer_id=customer_id, expected_assignment_id=expected_id,
                                               change_reason="Explicit source release")
        with pytest.raises(CustomerWorkflowConflict):
            transfer_primary_owner(db, customer_id=customer_id, new_user_id=8, operated_by=None,
                assignment_source=OKKI_MIRROR_ASSIGNMENT_SOURCE, change_reason="Mirror change")
        assert _primary(db, customer_id).user_id == 9


def test_multiple_company_ids_cannot_release_or_reassign_the_same_customer(engine):
    factory = _seed(engine)
    _source(factory, "2201", "Below Hair Studio", [71])
    sync_private_customers(factory)
    with factory.begin() as db:
        first_id = db.scalar(select(CustomerAccount.id))
        receipt = project_okki_customer(db, source_account_key=OKKI_MIRROR_ACCOUNT_KEY,
                                        payload={"company_id": "2202", "company_name": "Secondary Company"})
        second = db.scalar(select(CustomerExternalIdentity).where(
            CustomerExternalIdentity.customer_id == receipt.customer_id))
        second.customer_id = first_id
        second.source_record_id = None
    _source(factory, "2201", "Below Hair Studio", [])
    _source(factory, "2202", "Secondary Company", [81])
    assert sync_private_customers(factory)["identity_conflict"] == 2
    with factory() as db:
        assert _primary(db, first_id).user_id == 7


def test_legacy_disagreement_is_reviewed_and_only_a_matching_baseline_enables_release(engine):
    factory = _seed(engine)
    with factory.begin() as db:
        result = project_okki_customer(db, source_account_key=OKKI_MIRROR_ACCOUNT_KEY,
                                       payload={"company_id": "2201", "company_name": "Below Hair Studio"})
        customer_id = result.customer_id
        assign_customer(db, customer_id=customer_id, user_id=7, operated_by=1, assignment_role="primary",
                        assignment_source="import", change_reason="OKKI私海归属回填")
    _source(factory, "2201", "Below Hair Studio", [])
    assert sync_private_customers(factory)["legacy_owner_review"] == 1
    with factory() as db:
        assert _primary(db, customer_id).user_id == 7
    _source(factory, "2201", "Below Hair Studio", [71])
    result = sync_private_customers(factory)
    assert result.get("baselined", 0) + result.get("profile_refreshed", 0) == 1
    _source(factory, "2201", "Below Hair Studio", [])
    assert sync_private_customers(factory)["released"] == 1


def test_released_customer_profile_refresh_retries_after_a_committed_release(engine, monkeypatch):
    factory = _seed(engine)
    _source(factory, "2201", "Below Hair Studio", [71])
    sync_private_customers(factory)
    _source(factory, "2201", "Below Hair Studio", [])
    with monkeypatch.context() as patch:
        def unavailable(*args):
            raise RuntimeError("profile refresh temporarily unavailable")

        patch.setattr(okki_private_sync, "compile_customer_profile", unavailable)
        with pytest.raises(RuntimeError, match="completed with errors"):
            sync_private_customers(factory)
    with factory() as db:
        customer_id = db.scalar(select(CustomerAccount.id))
        assert _primary(db, customer_id) is None
        assert db.scalar(select(CustomerSourceRecord.id).where(CustomerSourceRecord.processing_status == "pending"))
    assert sync_private_customers(factory)["profiles_published"] == 1
    with factory() as db:
        assert db.scalar(select(CustomerSourceRecord.id).where(
            CustomerSourceRecord.processing_status == "pending")) is None
