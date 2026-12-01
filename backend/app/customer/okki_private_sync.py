"""Reconcile Ark customer records with the read-only OKKI private-customer mirror."""

import json
import logging
from collections import Counter, defaultdict

from sqlalchemy import and_, bindparam, func, or_, select, text, update
from sqlalchemy.orm import aliased

from app.auth.models import ArkRole, ArkUser, ArkUserExternalBinding, ArkUserRole
from app.core.config import get_settings
from app.core.time import beijing_now
from app.customer.identity_service import CustomerDomainError
from app.customer.logical_customer_service import logical_root_predicate
from app.customer.models import (
    CustomerAccount,
    CustomerAssignment,
    CustomerExternalIdentity,
    CustomerName,
    CustomerObjectOwnership,
    CustomerSourceRecord,
)
from app.customer.profile_service import compile_customer_profile
from app.customer.projection_common import append_raw, bind_source, safe_business_datetime, sha256
from app.customer.projection_okki import OKKI_MIRROR_ACCOUNT_KEY, project_okki_customer
from app.customer.workflow_service import (
    OKKI_MIRROR_ASSIGNMENT_SOURCE,
    CustomerWorkflowConflict,
    assign_customer,
    end_okki_mirror_primary_assignment,
    is_okki_mirror_assignment,
    transfer_primary_owner,
)
from app.portal.authority import lock_authority

logger = logging.getLogger("commission")
ASSIGNMENT_REASON = "同步小满私海主负责人"
RELEASE_REASON = "小满客户已转入公海"
MIRROR_COLUMNS = "company_id, company_name, owner_user_ids, update_time, updated_at AS mirror_updated_at"
OWNER_EVIDENCE_SCHEMA = "okki_mirror_owner_v1"
ACTIONABLE = frozenset({"create", "assign", "transfer", "release", "refresh", "baseline"})
OWNERSHIP_CHANGES = frozenset({"release", "transfer"})
PENDING_PRIORITY = {"release": 0, "transfer": 0, "create": 1, "assign": 1, "refresh": 2, "baseline": 3}
MAX_MUTATIONS_PER_RUN = 100


def _identifier(value):
    if type(value) is int:
        value = str(value)
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 20:
        number = int(value)
        if 0 < number < 2**64:
            return str(number)
    return None


def _owner_ids(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, list):
        return None
    result = {_identifier(owner) for owner in value}
    return None if None in result else result


def _active_bindings(db, owner_ids=None):
    # A second active binding is conflicting even if one employee is inactive.
    salesperson = (select(ArkUserRole.user_id).join(ArkRole, ArkRole.id == ArkUserRole.role_id)
        .where(ArkUserRole.user_id == ArkUser.id, ArkRole.name == "salesperson").exists())
    query = (select(ArkUserExternalBinding.external_account_id, ArkUser.id, ArkUser.is_active,
                    ArkUser.deleted_at, salesperson)
        .join(ArkUser, ArkUser.id == ArkUserExternalBinding.ark_user_id)
        .where(ArkUserExternalBinding.provider == "okki",
               ArkUserExternalBinding.binding_status == "active",
               ArkUserExternalBinding.deleted_at.is_(None)))
    if owner_ids is not None:
        if not owner_ids:
            return {}
        query = query.where(ArkUserExternalBinding.external_account_id.in_(owner_ids))
    bindings = defaultdict(list)
    for external_id, user_id, active, deleted_at, eligible in db.execute(query):
        bindings[external_id].append(user_id if active and deleted_at is None and eligible else None)
    return {external_id: users[0] for external_id, users in bindings.items()
            if len(users) == 1 and users[0] is not None}


def _identity_state(db, *, company_id=None, account_id=None):
    identity = CustomerExternalIdentity
    overlay = aliased(CustomerObjectOwnership)
    source_overlay = aliased(CustomerObjectOwnership)
    source = CustomerSourceRecord
    assignment = CustomerAssignment
    # Company identities follow the same logical owner order as portal onboarding.
    owner_id = func.coalesce(overlay.current_customer_id, source_overlay.current_customer_id,
                             source.customer_id, identity.customer_id)
    query = (select(identity, CustomerAccount, assignment).select_from(identity)
        .outerjoin(overlay, and_(overlay.object_type == "external_identity", overlay.object_id == identity.id))
        .outerjoin(source, source.id == identity.source_record_id)
        .outerjoin(source_overlay, and_(source_overlay.object_type == "source_record", source_overlay.object_id == source.id))
        .outerjoin(CustomerAccount, CustomerAccount.id == owner_id)
        .outerjoin(assignment, and_(assignment.customer_id == CustomerAccount.id,
            assignment.assignment_role == "primary", assignment.assignment_status == "active",
            assignment.effective_to.is_(None)))
        .where(identity.source_system == "okki", identity.source_account_key == OKKI_MIRROR_ACCOUNT_KEY,
               identity.identifier_type == "company_id", identity.status == "active"))
    if company_id is not None:
        query = query.where(identity.normalized_value == company_id)
    if account_id is not None:
        query = query.where(CustomerAccount.id == account_id)
    states = defaultdict(list)
    for row in db.execute(query):
        states[row[0].normalized_value].append(row)
    return states


def _mirror_rows(db, managed_ids):
    schema = get_settings().BUSINESS_DB_NAME
    length = "json_array_length" if db.bind.dialect.name == "sqlite" else "JSON_LENGTH"
    private_sql = text(f"SELECT {MIRROR_COLUMNS} FROM `{schema}`.customer_info "
                       f"WHERE LOWER(JSON_TYPE(owner_user_ids)) = 'array' AND {length}(owner_user_ids) > 0")
    rows = {_identifier(row.company_id): row for row in db.execute(private_sql)}
    # Find explicit releases for tracked customers by ID. The mirror has a much
    # larger public pool, so do not enumerate public customers or import them.
    remaining = sorted(managed_ids - rows.keys())
    if remaining:
        query = text(f"SELECT {MIRROR_COLUMNS} FROM `{schema}`.customer_info "
                     "WHERE company_id IN :company_ids").bindparams(bindparam("company_ids", expanding=True))
        for offset in range(0, len(remaining), 500):
            for row in db.execute(query, {"company_ids": remaining[offset:offset + 500]}):
                rows[_identifier(row.company_id)] = row
    return rows


def _decide(row, state, bindings):
    owners = _owner_ids(row.owner_user_ids)
    if owners is None:
        return "unknown_source", None
    if len(state) > 1:
        return "identity_conflict", None
    identity, account, primary = state[0] if state else (None, None, None)
    if identity is not None and (
        account is None or account.record_status != "active" or account.identity_status == "disputed"
        or identity.contact_id is not None or identity.verification_status != "verified"
        or identity.identity_strength != "strong" or identity.cardinality != "one_to_one"
    ):
        return "identity_conflict", None
    if primary is not None and primary.effective_from > beijing_now():
        return "future_assignment_review", None
    if not owners:
        return ("release", None) if is_okki_mirror_assignment(primary) else ("unchanged", None)
    users = {bindings.get(owner) for owner in owners}
    if primary is not None and primary.user_id in users:
        name = (row.company_name or "").strip()
        return ("refresh", None) if (
            (name and name != account.display_name and not account.canonical_company_name)
            or not account.current_profile_version_id
        ) else ("unchanged", None)
    if len(owners) != 1:
        return "shared_owner_review", None
    target = next(iter(users))
    if target is None:
        return "owner_binding_review", None
    if primary is not None:
        if not is_okki_mirror_assignment(primary):
            return "manual_owner_review", None
        return "transfer", target
    return ("create" if account is None else "assign"), target


def _project_name(db, row, company_id, account):
    name = (row.company_name or "").strip()
    if not name or len(name) > 255:
        return account, "name_review"
    if account is None:
        same_name = db.scalar(select(CustomerAccount.id).where(CustomerAccount.record_status == "active",
            or_(CustomerAccount.display_name == name, CustomerAccount.canonical_company_name == name)).limit(1))
        if same_name is not None:
            return None, "name_conflict"
    elif (account.display_name == name or account.canonical_company_name):
        return account, "unchanged"
    if account is not None:
        # A previous OKKI display name proves that this field came from the
        # mirror. A reviewed canonical or independent display name stays intact.
        prior_name = db.scalar(select(CustomerName.id).join(CustomerSourceRecord)
            .where(logical_root_predicate(CustomerName, "name", account.id), CustomerName.name == account.display_name,
                CustomerSourceRecord.source_system == "okki",
                CustomerSourceRecord.source_account_key == OKKI_MIRROR_ACCOUNT_KEY,
                CustomerSourceRecord.source_entity_type == "customer",
                CustomerSourceRecord.external_record_id == company_id,
                CustomerSourceRecord.processing_status == "processed").limit(1))
        if prior_name is None:
            return account, "name_review"
    payload = {"company_id": company_id, "company_name": name}
    if row.update_time:
        payload["updated_at"] = str(row.update_time)
    receipt = project_okki_customer(db, source_account_key=OKKI_MIRROR_ACCOUNT_KEY, payload=payload)
    if receipt.status != "processed" or receipt.customer_id is None:
        raise CustomerWorkflowConflict("OKKI_CUSTOMER_PROJECTION_FAILED")
    if account is None:
        return db.get(CustomerAccount, receipt.customer_id), "created"
    if receipt.customer_id != account.id:
        raise CustomerWorkflowConflict("OKKI_CUSTOMER_IDENTITY_CHANGED")
    account.display_name = name
    account.updated_at = beijing_now()
    account.profile_input_seq += 1
    return account, "renamed"


def _mirror_row(db, company_id):
    schema = get_settings().BUSINESS_DB_NAME
    return db.execute(text(f"SELECT {MIRROR_COLUMNS} FROM `{schema}`.customer_info "
                           "WHERE company_id = :company_id"), {"company_id": company_id}).one_or_none()


def _mirror_evidence_query():
    return (
        CustomerSourceRecord.source_system == "okki",
        CustomerSourceRecord.source_account_key == OKKI_MIRROR_ACCOUNT_KEY,
        CustomerSourceRecord.source_entity_type == "customer",
        CustomerSourceRecord.payload_schema_version == OWNER_EVIDENCE_SCHEMA,
    )


def _owner_evidence(db, row, company_id, current_primary, decision):
    # update_time is the company profile timestamp. updated_at is the mirror
    # row revision, including owner-only updates performed by the owner writer.
    revision = safe_business_datetime(row.mirror_updated_at)
    if revision is None:
        return None
    fingerprint = sha256(sorted(_owner_ids(row.owner_user_ids)))
    prior = db.scalar(select(CustomerSourceRecord).where(*_mirror_evidence_query(),
        CustomerSourceRecord.external_record_id == company_id,
        CustomerSourceRecord.processing_status.in_(("pending", "processed")))
        .order_by(CustomerSourceRecord.occurred_at.desc(), CustomerSourceRecord.id.desc()).limit(1))
    if prior is not None and (revision < prior.occurred_at or
        (revision == prior.occurred_at and fingerprint != prior.payload_json["owner_fingerprint"])):
        return None
    if decision in OWNERSHIP_CHANGES and (
        prior is None or prior.payload_json.get("primary_assignment_id") != current_primary.id
    ):
        return None
    return revision, fingerprint


def _save_owner_evidence(db, company_id, account_id, primary, evidence, outcome):
    revision, fingerprint = evidence
    record = append_raw(db, source_system="okki", source_account_key=OKKI_MIRROR_ACCOUNT_KEY,
        source_entity_type="customer", external_record_id=company_id, schema_version=OWNER_EVIDENCE_SCHEMA,
        payload={"company_id": company_id, "mirror_updated_at": revision.isoformat(),
                 "owner_fingerprint": fingerprint, "operation": outcome,
                 "primary_assignment_id": primary.id if primary is not None else None},
        occurred_at=revision, captured_at=beijing_now(), sync_cursor=None)
    bind_source(record, account_id)
    # A pending receipt also queues the derived profile refresh. Its owner
    # revision is committed and valid even if the separate compiler must retry.
    if outcome == "baselined":
        record.processing_status = "processed"


def _refresh_pending_profiles(session_factory, counts):
    pending_by_customer = defaultdict(list)
    with session_factory() as db:
        pending = db.execute(select(CustomerSourceRecord.id, CustomerSourceRecord.customer_id)
            .where(*_mirror_evidence_query(), CustomerSourceRecord.processing_status == "pending")
            .order_by(CustomerSourceRecord.id).limit(MAX_MUTATIONS_PER_RUN)).all()
        for record_id, customer_id in pending:
            pending_by_customer[customer_id].append(record_id)
    for customer_id, record_ids in pending_by_customer.items():
        try:
            compiled = compile_customer_profile(session_factory, customer_id)
            if any(state.status != "current" for state in compiled.projections.values()):
                raise RuntimeError("Customer profile projection not current")
            with session_factory.begin() as db:
                db.execute(update(CustomerSourceRecord).where(CustomerSourceRecord.id.in_(record_ids),
                    CustomerSourceRecord.processing_status == "pending").values(processing_status="processed"))
            counts["profiles_published"] += 1
        except Exception as exc:
            counts["failed"] += 1
            message = f"OKKI private customer profile refresh failed: {customer_id} ({type(exc).__name__})"
            logger.warning(message)
            print(message, flush=True)


def _reconcile(db, company_id, *, initialize_baseline=False):
    if db.get_bind().dialect.name == "mysql":
        db.connection(execution_options={"isolation_level": "READ COMMITTED"})
    lock_authority(db, force=True)
    row = _mirror_row(db, company_id)
    if row is None:
        return None, "missing_source"
    state = _identity_state(db, company_id=company_id).get(company_id, ())
    owners = _owner_ids(row.owner_user_ids) or ()
    bindings = _active_bindings(db, owners)
    decision, target = _decide(row, state, bindings)
    _, account, primary = state[0] if state else (None, None, None)
    if decision == "unchanged" and initialize_baseline and is_okki_mirror_assignment(primary):
        if primary.user_id in {bindings.get(owner) for owner in owners}:
            decision = "baseline"
    if decision not in ACTIONABLE:
        return None, decision
    if account is not None and len(_identity_state(db, account_id=account.id)) != 1:
        return None, "identity_conflict"
    evidence = _owner_evidence(db, row, company_id, primary, decision)
    if evidence is None:
        return None, "source_version_review"
    if decision == "baseline":
        outcome = "baselined"
    elif decision == "release":
        end_okki_mirror_primary_assignment(db, customer_id=account.id, expected_assignment_id=primary.id,
                                           change_reason=RELEASE_REASON)
        outcome = "released"
    elif decision == "refresh":
        account, outcome = _project_name(db, row, company_id, account)
        if outcome != "renamed" and account.current_profile_version_id:
            return None, outcome
        if outcome != "renamed":
            outcome = "profile_refreshed"
    else:
        account, name_outcome = _project_name(db, row, company_id, account)
        if account is None:
            return None, name_outcome
        if decision == "transfer":
            primary = transfer_primary_owner(db, customer_id=account.id, new_user_id=target, operated_by=None,
                assignment_source=OKKI_MIRROR_ASSIGNMENT_SOURCE, change_reason=ASSIGNMENT_REASON)
            outcome = "transferred"
        else:
            primary = assign_customer(db, customer_id=account.id, user_id=target, assignment_role="primary",
                assignment_source=OKKI_MIRROR_ASSIGNMENT_SOURCE, operated_by=None, change_reason=ASSIGNMENT_REASON)
            outcome = "created" if decision == "create" else "assigned"
    _save_owner_evidence(db, company_id, account.id, primary, evidence, outcome)
    if _mirror_row(db, company_id) != row:
        raise CustomerWorkflowConflict("OKKI_MIRROR_CHANGED_DURING_RECONCILIATION")
    return account.id, outcome


def sync_private_customers(session_factory):
    """Scan the small private scope and recheck each change in its own transaction."""
    counts = Counter()
    review_examples = defaultdict(list)
    with session_factory() as db:
        states = _identity_state(db)
        bindings = _active_bindings(db)
        observed_ids = set(db.scalars(select(CustomerSourceRecord.external_record_id).distinct().where(
            *_mirror_evidence_query(), CustomerSourceRecord.processing_status.in_(("pending", "processed")))))
        managed_ids = {company_id for company_id, rows in states.items()
                       if _identifier(company_id) and any(is_okki_mirror_assignment(row[2]) for row in rows)}
        source_rows = _mirror_rows(db, managed_ids)
        counts["missing_source"] = len(managed_ids - source_rows.keys())
        account_counts = Counter(account.id for rows in states.values() for _, account, _ in rows if account)
        pending = []
        for company_id, row in source_rows.items():
            if company_id is None:
                counts["invalid_company_id"] += 1
                continue
            state = states.get(company_id, ())
            if any(account and account_counts[account.id] > 1 for _, account, _ in state):
                decision = "identity_conflict"
            else:
                decision, _ = _decide(row, state, bindings)
                if company_id not in observed_ids:
                    if decision in OWNERSHIP_CHANGES:
                        decision = "legacy_owner_review"
                    elif decision == "unchanged" and company_id in managed_ids:
                        decision = "baseline" if _owner_ids(row.owner_user_ids) else decision
            if decision in ACTIONABLE:
                pending.append((decision, company_id))
            else:
                counts[decision] += 1
                if decision != "unchanged" and len(review_examples[decision]) < 10:
                    review_examples[decision].append(company_id)
    # Apply releases and transfers before backfilling new records.
    pending.sort(key=lambda item: (PENDING_PRIORITY[item[0]], int(item[1])))
    applied = 0
    for index, (decision, company_id) in enumerate(pending):
        if applied >= MAX_MUTATIONS_PER_RUN:
            counts["deferred"] = len(pending) - index
            break
        try:
            with session_factory.begin() as db:
                customer_id, outcome = _reconcile(db, company_id, initialize_baseline=decision == "baseline")
            counts[outcome] += 1
            if customer_id is not None or outcome == "baselined":
                applied += 1
            if customer_id is None and outcome != "unchanged" and len(review_examples[outcome]) < 10:
                review_examples[outcome].append(company_id)
        except (CustomerWorkflowConflict, CustomerDomainError) as exc:
            counts["workflow_review"] += 1
            reason = getattr(exc, "error_code", str(exc))
            message = f"OKKI private customer reconciliation needs review: {company_id} ({reason})"
            logger.warning(message)
            print(message, flush=True)
        except Exception as exc:
            counts["failed"] += 1
            message = f"OKKI private customer reconciliation failed: {company_id} ({type(exc).__name__})"
            logger.warning(message)
            print(message, flush=True)
    _refresh_pending_profiles(session_factory, counts)
    if review_examples:
        logger.warning("OKKI private customer review examples: %s", dict(review_examples))
        print(f"OKKI private customer review examples: {dict(review_examples)}", flush=True)
    if counts["failed"]:
        raise RuntimeError(f"OKKI private customer sync completed with errors: {dict(counts)}")
    return dict(counts)
