"""Owners pick any qualified colleague as collaborator; the customer grant follows the collaborator (2026-12-12)."""
import pytest
from sqlalchemy import select

from app.domestic_followup import collaboration_access as access, collaboration_admin as admin
from app.domestic_followup import collaboration_projection as views
from app.domestic_followup.collaboration_access import create_initial_responsibility
from app.domestic_followup.collaboration_models import FollowupCollaborator, FollowupScope
from app.domestic_followup.collaboration_schemas import CollaborationActionIn, ScopeIn
from app.domestic_followup.collaboration_service import apply_action
from app.domestic_followup.collaboration_tasks import ConflictError
from tests.domestic_followup_helpers import followup_client, grant, make_customer, make_user


def _claims(person, *permissions):
    return {"sub": str(person.id), "permissions": [access.READ, access.WRITE, *permissions]}


def _act(db, person, customer, action, **kwargs):
    version = access.responsibility_for(db, customer.id).version
    return apply_action(db, _claims(person), customer.id, CollaborationActionIn(
        action=action, version=version, idempotency_key=f"k-{action}-{version}-{kwargs.get('collaborator_user_id')}",
        **kwargs,
    ))


def _scopes(db, member, customer):
    return db.scalars(select(FollowupScope).where(
        FollowupScope.user_id == member.id, FollowupScope.scope_key == f"c:{customer.id}")).all()


@pytest.fixture
def team(db):
    owner, colleague, reader, leaver, configured = (
        make_user(db, f"collab-{label}") for label in ("owner", "colleague", "reader", "leaver", "configured"))
    for person in (owner, colleague, leaver, configured):
        grant(db, person, access.READ, access.WRITE)
    grant(db, reader, access.READ)
    leaver.is_active = False
    manager = make_user(db, "collab-manager")
    grant(db, manager, access.READ, access.COORDINATE, access.ADMIN)
    customer = make_customer(db, owner, "成都协作客户")
    create_initial_responsibility(db, customer.id, owner.id)
    db.flush()
    return dict(owner=owner, colleague=colleague, reader=reader, leaver=leaver, configured=configured,
                manager=_claims(manager, access.COORDINATE, access.ADMIN), customer=customer)


def _candidate_ids(db, person, customer, purpose):
    return {row["user_id"] for row in views.candidates(db, _claims(person), customer, purpose)}


def test_collaborator_candidates_ignore_scope_but_require_live_read_write(db, team):
    owner, customer = team["owner"], team["customer"]
    assert not access.in_scope(db, team["colleague"].id, customer.id)
    assert _candidate_ids(db, owner, customer, "collaborator") >= {team["colleague"].id, team["configured"].id}
    excluded = {owner.id, team["reader"].id, team["leaver"].id}
    assert not excluded & _candidate_ids(db, owner, customer, "collaborator")
    # Handoff and reassignment keep the scope rule.
    assert _candidate_ids(db, owner, customer, "handoff") == set()

    _act(db, owner, customer, "add_collaborator", collaborator_user_id=team["colleague"].id)
    assert team["colleague"].id not in _candidate_ids(db, owner, customer, "collaborator")
    assert team["colleague"].id in _candidate_ids(db, owner, customer, "handoff")


def test_candidates_endpoint_switches_rule_by_purpose(db, team):
    owner, customer = team["owner"], team["customer"]
    path = f"/api/domestic-followup/collaboration/{customer.id}/candidates"
    with followup_client(db, owner, (access.READ, access.WRITE)) as client:
        default = client.get(path)
        collaborators = client.get(path, params={"purpose": "collaborator"})
        assert client.get(path, params={"purpose": "anyone"}).status_code == 422
    assert default.status_code == 200 and default.json()["data"] == []
    assert team["colleague"].id in {row["user_id"] for row in collaborators.json()["data"]}


def test_adding_collaborator_grants_customer_once_and_enables_development(db, team):
    owner, colleague, customer = team["owner"], team["colleague"], team["customer"]
    _act(db, owner, customer, "add_collaborator", collaborator_user_id=colleague.id)
    scope, = _scopes(db, colleague, customer)
    assert scope.grant_source == access.COLLABORATOR_GRANT and scope.customer_id == customer.id
    assert access.can_develop(db, _claims(colleague), customer)
    assert access.has_history_access(db, _claims(colleague), customer)
    with pytest.raises(ConflictError):
        _act(db, owner, customer, "add_collaborator", collaborator_user_id=colleague.id)
    assert len(_scopes(db, colleague, customer)) == 1


@pytest.mark.parametrize("member, error", [("reader", PermissionError), ("leaver", PermissionError),
                                           ("owner", ValueError)])
def test_server_rejects_unqualified_collaborators(db, team, member, error):
    with pytest.raises(error), db.begin_nested():
        _act(db, team["owner"], team["customer"], "add_collaborator", collaborator_user_id=team[member].id)
    assert db.scalar(select(FollowupCollaborator)) is None
    if member != "owner":
        assert _scopes(db, team[member], team["customer"]) == []


def test_removing_collaborator_only_withdraws_the_automatic_grant(db, team):
    owner, colleague, configured, customer = team["owner"], team["colleague"], team["configured"], team["customer"]
    admin.add_scope(db, team["manager"], ScopeIn(user_id=configured.id, customer_id=customer.id))
    for member in (colleague, configured):
        _act(db, owner, customer, "add_collaborator", collaborator_user_id=member.id)
    configured_scope, = _scopes(db, configured, customer)
    assert configured_scope.grant_source is None

    for member in (colleague, configured):
        _act(db, owner, customer, "remove_collaborator", collaborator_user_id=member.id)
    assert _scopes(db, colleague, customer) == []
    assert not access.has_summary_access(db, _claims(colleague), customer)
    assert _scopes(db, configured, customer) == [configured_scope]
    owner_scope, = _scopes(db, owner, customer)
    assert owner_scope.grant_source is None


def test_admin_configuring_an_automatic_grant_keeps_it_after_removal(db, team):
    owner, colleague, customer = team["owner"], team["colleague"], team["customer"]
    _act(db, owner, customer, "add_collaborator", collaborator_user_id=colleague.id)
    admin.add_scope(db, team["manager"], ScopeIn(user_id=colleague.id, customer_id=customer.id))
    _act(db, owner, customer, "remove_collaborator", collaborator_user_id=colleague.id)
    assert len(_scopes(db, colleague, customer)) == 1


def test_collaborator_who_became_owner_keeps_grant_when_later_removed(db, team):
    owner, colleague, configured, customer = team["owner"], team["colleague"], team["configured"], team["customer"]
    _act(db, owner, customer, "add_collaborator", collaborator_user_id=colleague.id)
    offered = _act(db, owner, customer, "offer_handoff", recipient_user_id=colleague.id, reason="换人",
                   summary="接续")
    _act(db, colleague, customer, "accept_handoff", handoff_id=offered["handoff"]["id"], handoff_version=1)
    scope, = _scopes(db, colleague, customer)
    assert scope.grant_source is None
    # The former owner becomes a collaborator again under the new owner, then is removed.
    _act(db, colleague, customer, "add_collaborator", collaborator_user_id=configured.id)
    offered = _act(db, colleague, customer, "offer_handoff", recipient_user_id=configured.id, reason="再换",
                   summary="接续")
    _act(db, configured, customer, "accept_handoff", handoff_id=offered["handoff"]["id"], handoff_version=1)
    _act(db, configured, customer, "add_collaborator", collaborator_user_id=colleague.id)
    _act(db, configured, customer, "remove_collaborator", collaborator_user_id=colleague.id)
    assert _scopes(db, colleague, customer) == [scope]


def test_pending_handoff_recipient_keeps_grant_until_handoff_is_settled(db, team):
    owner, colleague, customer = team["owner"], team["colleague"], team["customer"]
    _act(db, owner, customer, "add_collaborator", collaborator_user_id=colleague.id)
    offered = _act(db, owner, customer, "offer_handoff", recipient_user_id=colleague.id, reason="换人",
                   summary="接续")
    with pytest.raises(ConflictError, match="交接"), db.begin_nested():
        _act(db, owner, customer, "remove_collaborator", collaborator_user_id=colleague.id)
    assert len(_scopes(db, colleague, customer)) == 1
    _act(db, owner, customer, "withdraw_handoff", handoff_id=offered["handoff"]["id"], handoff_version=1)
    _act(db, owner, customer, "remove_collaborator", collaborator_user_id=colleague.id)
    assert _scopes(db, colleague, customer) == []


def test_only_owner_lists_collaborator_candidates(db, team):
    manager_claims, customer = team["manager"], team["customer"]
    admin.add_scope(db, manager_claims, ScopeIn(user_id=int(manager_claims["sub"]), customer_id=customer.id))
    assert access.can_coordinate(db, manager_claims, customer)
    handoff = {row["user_id"] for row in views.candidates(db, manager_claims, customer, "handoff")}
    assert handoff == {team["owner"].id}
    with pytest.raises(PermissionError):
        views.candidates(db, manager_claims, customer, "collaborator")


def test_release_withdraws_automatic_grants_but_keeps_permanent_ones(db, team):
    owner, colleague, configured, customer = team["owner"], team["colleague"], team["configured"], team["customer"]
    admin.add_scope(db, team["manager"], ScopeIn(user_id=configured.id, customer_id=customer.id))
    for member in (colleague, configured):
        _act(db, owner, customer, "add_collaborator", collaborator_user_id=member.id)
    _act(db, owner, customer, "release", reason="不再跟进")
    assert db.scalar(select(FollowupCollaborator)) is None
    assert _scopes(db, colleague, customer) == []
    assert not access.has_summary_access(db, _claims(colleague), customer)
    assert len(_scopes(db, configured, customer)) == 1
    assert len(_scopes(db, owner, customer)) == 1


def test_follow_release_to_public_sea_withdraws_automatic_grants(db, team):
    from app.domestic_followup.public_sea_hooks import end_for_follow_release

    owner, colleague, configured, customer = team["owner"], team["colleague"], team["configured"], team["customer"]
    _act(db, owner, customer, "add_collaborator", collaborator_user_id=colleague.id)
    _act(db, owner, customer, "add_collaborator", collaborator_user_id=configured.id)
    admin.add_scope(db, team["manager"], ScopeIn(user_id=configured.id, customer_id=customer.id))
    other = make_customer(db, owner, "另一个客户")
    create_initial_responsibility(db, other.id, owner.id)
    _act(db, owner, other, "add_collaborator", collaborator_user_id=colleague.id)
    end_for_follow_release(db, [customer.id])
    db.flush()
    assert _scopes(db, colleague, customer) == []
    assert len(_scopes(db, configured, customer)) == 1
    # Collaboration on a customer that was not released is untouched.
    assert len(_scopes(db, colleague, other)) == 1
    assert db.get(FollowupCollaborator, (other.id, colleague.id)) is not None


def test_removed_collaborator_still_handles_assigned_service_tasks(db, team):
    """Assigned action/maintenance tasks are handled by assignee identity, not by customer scope."""
    from datetime import date

    from app.domestic_followup import task_service
    from app.domestic_followup.task_service import upsert_task

    owner, colleague, customer = team["owner"], team["colleague"], team["customer"]
    _act(db, owner, customer, "add_collaborator", collaborator_user_id=colleague.id)
    action, _ = upsert_task(db, source_key=f"action-{customer.id}", customer_id=customer.id, task_type="action",
                            assignee_user_id=colleague.id, due_date=date(2026, 12, 20), title="寄样")
    upkeep, _ = upsert_task(db, source_key=f"upkeep-{customer.id}", customer_id=customer.id, task_type="plan",
                            assignee_user_id=colleague.id, due_date=date(2026, 12, 21), title="回访",
                            purpose="maintenance")
    _act(db, owner, customer, "remove_collaborator", collaborator_user_id=colleague.id)
    claims = _claims(colleague)
    assert _scopes(db, colleague, customer) == []
    assert views.may_view(db, claims, customer)
    assert task_service.is_task_actor(db, claims, upkeep, lock=True)
    task_service.snooze(db, claims, upkeep.id, days=1)
    assert task_service.complete_action(db, claims, action.id, "已寄出").status == "done"
