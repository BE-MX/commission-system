"""Build the TM display page inside the current request's read snapshot."""

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased

from app.auth.models import ArkUserExternalBinding
from app.client_desk import private_scope
from .models import AlibabaFeedItem as Item, AlibabaFeedLink as Link

REVIEW_BUYER = "资料待重新确认"


def owner_filter(db, source, uid):
    # Use no-pad, case-sensitive comparison even on legacy binding columns.
    collation = "utf8mb4_0900_bin" if db.get_bind().dialect.name == "mysql" else "BINARY"
    binding = ArkUserExternalBinding
    account = binding.external_account_id.collate(collation)
    # A derived table keeps MySQL from pushing the outer JSON comparison into HAVING.
    bound = (
        select(account.label("external_id"))
        .where(
            binding.provider.collate(collation) == "alibaba_icbu",
            binding.binding_status == "active",
            binding.deleted_at.is_(None),
        )
        .group_by(account)
        .having(func.count() == 1, func.max(binding.ark_user_id) == uid)
        .subquery()
    )
    external = Item.snapshot["assignee_external_user_id"].as_string().collate(collation)
    name = Item.snapshot["assignee_name"].as_string().collate(collation)
    aliases = [key for key, owner in (source.owner_aliases or {}).items() if owner == uid]
    has_external = and_(external.is_not(None), external != "")
    return or_(
        and_(has_external, external.in_(select(bound.c.external_id))), and_(~has_external, name.in_(aliases))
    )


def _owned_items(db, source, uid):
    # An active link takes precedence. After revocation only the newest prior
    # customer's live scope can authorize even a redacted repair row.
    history = aliased(Link)
    latest = (
        select(history.id)
        .where(
            history.user_id == uid,
            history.source_account_uid == Item.source_account_uid,
            history.collection_generation == Item.collection_generation,
            history.record_type == Item.record_type,
            history.inquiry_id == Item.inquiry_id,
        )
        .order_by(history.deleted_at.is_(None).desc(), history.id.desc())
        .limit(1)
        .correlate(Item)
        .scalar_subquery()
    )
    return (
        db.query(Item, Link)
        .select_from(Item)
        .outerjoin(Link, Link.id == latest)
        .filter(
            Item.is_current.is_(True),
            Item.source_account_uid == source.source_account_uid,
            Item.collection_generation == source.collection_generation,
            owner_filter(db, source, uid),
        )
        .populate_existing()
    )


def _visibility(link, mapping_version):
    if link is None:
        return "visible"
    if link.deleted_at is not None:
        return "link_revoked"
    if link.mapping_version != mapping_version:
        return "mapping_changed"
    return "visible"


def _search_page(query, source, keyword, offset, size):
    # Keep Python casefold and the original buyer-object search semantics.
    # Message identities are needed only after a legacy withdrawal.
    columns = [
        Item.id,
        Item.inquiry_id,
        Item.snapshot["buyer"],
        Item.snapshot["assignee_name"].as_string(),
        Link,
    ]
    if source.legacy_identity_blocked:
        columns.append(Item.snapshot["messages"])
    needle = keyword.casefold()
    ids = []
    total = 0
    for item_id, inquiry_id, buyer, owner, link, *extra in query.with_entities(*columns):
        if extra and any(not m.get("message_id") for m in extra[0] or []):
            continue
        if _visibility(link, source.mapping_version) != "visible":
            buyer, owner = {"name": REVIEW_BUYER}, None
        if (
            needle
            and needle
            not in " ".join(str(v or "") for v in (buyer or {}, inquiry_id, owner, source.name)).casefold()
        ):
            continue
        if offset <= total < offset + size:
            ids.append(item_id)
        total += 1
    return total, query.filter(Item.id.in_(ids)).all() if ids else []


def record_page(db, user, uid, source, *, linked, company_id, page, page_size, keyword):
    if source is None or source.consent_state != "authorized" or not source.crm_shared:
        return 0, []
    query = _owned_items(db, source, uid)
    if source.legacy_identity_blocked:
        query = query.filter(
            Item.schema_version != "ark_alibaba_feed_v1",
            Item.conversation_id.is_not(None),
            Item.conversation_id != "",
        )
    effective = and_(
        Link.id.is_not(None), Link.deleted_at.is_(None), Link.mapping_version == source.mapping_version
    )
    if linked != "all":
        query = query.filter(effective if linked == "linked" else ~effective)
    if company_id is not None:
        # The caller has already checked this customer's live private scope.
        query = query.filter(effective, Link.company_id == company_id)
    else:
        companies = query.with_entities(Link.company_id).filter(Link.id.is_not(None)).distinct()
        allowed = []
        for (customer,) in companies:
            try:
                private_scope.assert_company_access(db, user, customer)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
            else:
                allowed.append(customer)
        query = query.filter(or_(Link.id.is_(None), Link.company_id.in_(allowed)))

    offset = (page - 1) * page_size
    ordered = query.order_by(Item.observed_at.desc(), Item.id.desc())
    if keyword or source.legacy_identity_blocked:
        total, rows = _search_page(ordered, source, keyword, offset, page_size)
    else:
        total = query.with_entities(func.count(Item.id)).scalar()
        rows = ordered.offset(offset).limit(page_size).all() if total > offset else []
    result = []
    for item, link in rows:
        visibility = _visibility(link, source.mapping_version)
        result.append((item, link if visibility == "visible" else None, visibility))
    return total, result
