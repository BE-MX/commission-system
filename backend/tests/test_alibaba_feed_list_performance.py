"""List pagination and authority must stay correct as a shop's feed grows."""

from copy import deepcopy

import pytest
from sqlalchemy import event

from app.alibaba_feed import business_service as service
from app.alibaba_feed.models import AlibabaFeedItem, AlibabaFeedLink, AlibabaFeedSource
from app.auth.models import ArkUserExternalBinding
from tests.test_alibaba_feed_auth import feed  # noqa: F401
from tests.test_alibaba_feed_business import business, link  # noqa: F401
from tests.test_alibaba_feed_core import NOW


def add_item(db, item_id, *, owner="Seller A", external_id=None):
    snapshot = deepcopy(db.get(AlibabaFeedItem, 1).snapshot)
    snapshot["assignee_name"] = owner
    if external_id is not None:
        snapshot["assignee_external_user_id"] = external_id
    row = AlibabaFeedItem(
        id=item_id,
        batch_id="batch",
        record_index=item_id,
        source_account_uid="shop-a",
        collection_generation=1,
        record_type="tm",
        inquiry_id=f"record-{item_id}",
        observed_at=NOW,
        snapshot_hash="d" * 64,
        snapshot=snapshot,
        outcome="current_updated",
        is_current=True,
        window_result="in_window",
        issues=[],
    )
    db.add(row)
    return row


def counted_list(db):
    statements = []

    def record(_conn, _cursor, statement, _params, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        result = service.list_records(db, {"sub": "1"}, page_size=2)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return result, len(statements)


def test_unowned_candidates_do_not_add_per_record_queries(business):
    _, db, _, _, _ = business
    before, small = counted_list(db)
    for item_id in range(2, 62):
        add_item(db, item_id, owner="Another seller")
    db.commit()
    after, large = counted_list(db)
    assert before["total"] == after["total"] == 1
    assert [r["id"] for r in after["items"]] == [1]
    assert large <= small + 4, (small, large)


def test_second_page_is_taken_after_authority_filter_with_exact_total(business):
    _, db, _, _, _ = business
    for item_id in range(2, 14):
        add_item(db, item_id, owner="Seller A" if item_id % 2 == 0 else "Another seller")
    db.commit()
    data = service.list_records(db, {"sub": "1"}, page=2, page_size=2)
    assert data["total"] == 7
    assert [r["id"] for r in data["items"]] == [8, 6]
    assert data["page"] == 2 and data["page_size"] == 2
    assert service.list_records(db, {"sub": "1"}, page=5, page_size=2)["items"] == []


def test_list_requires_exact_alias_and_external_binding_without_fallback(business):
    _, db, _, _, _ = business
    add_item(db, 2, owner="seller a")
    add_item(db, 3, owner="Seller A ")
    add_item(db, 4, external_id="Employee-A")
    add_item(db, 5, external_id="employee-a")
    add_item(db, 6, external_id="Unbound")
    db.add(
        ArkUserExternalBinding(
            id=1,
            ark_user_id=1,
            provider="alibaba_icbu",
            external_account_id="Employee-A",
            binding_status="active",
        )
    )
    db.commit()
    result = service.list_records(db, {"sub": "1"})
    assert result["total"] == 2
    assert [row["id"] for row in result["items"]] == [4, 1]
    db.add(
        ArkUserExternalBinding(
            id=2,
            ark_user_id=1,
            provider="alibaba_icbu",
            external_account_id="Employee-A",
            binding_status="active",
        )
    )
    db.commit()
    # Duplicate exact bindings are ambiguous even when both target this user.
    assert service.list_records(db, {"sub": "1"})["total"] == 1


def test_keyword_preserves_casefold_buyer_fields_and_filtered_page_total(business):
    _, db, _, _, _ = business
    for item_id in range(2, 8):
        item = add_item(db, item_id)
        item.snapshot = {**item.snapshot, "buyer": {"name": "Straße", "country": "DE"}}
    db.commit()
    result = service.list_records(db, {"sub": "1"}, keyword="STRASSE", page=2, page_size=2)
    assert result["total"] == 6
    assert [row["id"] for row in result["items"]] == [5, 4]
    assert service.list_records(db, {"sub": "1"}, keyword="country")["total"] >= 6
    assert service.list_records(db, {"sub": "1"}, keyword="SHOP A")["total"] == 7
    assert service.list_records(db, {"sub": "1"}, keyword="Synthetic secret text")["total"] == 0


@pytest.mark.parametrize("state", ["revoked", "mapping_changed"])
def test_redacted_rows_search_only_public_fields_and_respect_live_customer_scope(business, state):
    client, db, headers, scope, _ = business
    created = link(client, headers).json()["data"]
    if state == "revoked":
        db.get(AlibabaFeedLink, created["id"]).deleted_at = NOW
    else:
        db.query(AlibabaFeedSource).one().mapping_version += 1
    db.commit()
    result = service.list_records(db, {"sub": "1"})
    assert result["total"] == 1
    row = result["items"][0]
    assert row["visibility_state"] == ("link_revoked" if state == "revoked" else state)
    assert row["buyer"] == {"name": "资料待重新确认"}
    assert row["assignee_name"] is None and row["link"] is None
    assert service.list_records(db, {"sub": "1"}, keyword="Seller A")["total"] == 0
    assert service.list_records(db, {"sub": "1"}, keyword="资料待重新确认")["total"] == 1
    assert service.list_records(db, {"sub": "1"}, linked="linked")["total"] == 0
    assert service.list_records(db, {"sub": "1"}, linked="unlinked")["total"] == 1
    scope[1].remove(101)
    assert service.list_records(db, {"sub": "1"})["total"] == 0
