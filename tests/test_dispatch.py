"""Unit tests for action dispatch + enqueue against a FakeClient (no DBOS)."""

import pytest

from streamlit_dbos import (
    AuthorizationError,
    Policy,
    User,
    dispatch_action,
    enqueue_workflow,
)

# A policy mirroring the demo: approvers respond, admins manage, approvers/admins
# start expenses, operators/approvers start everything else.
DEMO_POLICY = Policy(
    start={"expense": ["approver"], "*": ["operator", "approver"]},
    respond=["approver"],
    manage=["admin"],
    admin_roles=["admin"],
)
APPROVER = User("alice", ["approver", "operator"])
OPERATOR = User("omar", ["operator"])
ADMIN = User("root", ["admin"])


# ---------------------------------------------------------------------------
# dispatch_action — no-ops
# ---------------------------------------------------------------------------
def test_dispatch_none_action(fake_client):
    assert dispatch_action(fake_client, None) is None
    assert fake_client.sent == []


def test_dispatch_empty_action(fake_client):
    # An empty dict is falsy, so it short-circuits the no-op guard.
    assert dispatch_action(fake_client, {}) is None
    assert fake_client.sent == []


def test_dispatch_action_dict_without_action_key(fake_client):
    # A non-empty dict that simply lacks an "action" key is *not* a no-op:
    # kind == None falls through to the unknown-action branch.
    msg = dispatch_action(fake_client, {"nonce": 5})
    assert msg == "Unknown action: None"
    assert fake_client.sent == []


def test_dispatch_refresh(fake_client):
    msg = dispatch_action(fake_client, {"action": "refresh", "nonce": 1})
    assert msg is None
    assert fake_client.sent == []


def test_dispatch_unknown_action(fake_client):
    msg = dispatch_action(fake_client, {"action": "explode", "workflow_id": "w"})
    assert msg == "Unknown action: explode"


# ---------------------------------------------------------------------------
# dispatch_action — respond
# ---------------------------------------------------------------------------
def test_dispatch_respond_sends_payload(fake_client):
    action = {
        "action": "respond",
        "workflow_id": "wf-1",
        "topic": "decision",
        "payload": {"approved": True},
    }
    msg = dispatch_action(fake_client, action)
    assert msg == "Sent response to workflow wf-1"
    assert len(fake_client.sent) == 1
    wid, payload, topic = fake_client.sent[0]
    assert wid == "wf-1"
    assert topic == "decision"
    # no user -> no actor stamping
    assert payload == {"approved": True}


def test_dispatch_respond_stamps_actor_on_dict_payload(fake_client):
    action = {
        "action": "respond",
        "workflow_id": "wf-1",
        "topic": "decision",
        "payload": {"approved": True},
    }
    msg = dispatch_action(fake_client, action, user=APPROVER, policy=DEMO_POLICY)
    assert msg == "Sent response to workflow wf-1 by alice"
    _, payload, _ = fake_client.sent[0]
    assert payload["approved"] is True
    assert payload["_actor"] == "alice"
    assert payload["_roles"] == ["approver", "operator"]


def test_dispatch_respond_does_not_stamp_non_dict_payload(fake_client):
    action = {
        "action": "respond",
        "workflow_id": "wf-1",
        "topic": "decision",
        "payload": "just text",
    }
    dispatch_action(fake_client, action, user=APPROVER, policy=DEMO_POLICY)
    _, payload, _ = fake_client.sent[0]
    assert payload == "just text"


# ---------------------------------------------------------------------------
# dispatch_action — manage (cancel / resume / fork)
# ---------------------------------------------------------------------------
def test_dispatch_cancel(fake_client):
    msg = dispatch_action(fake_client, {"action": "cancel", "workflow_id": "w"})
    assert msg == "Cancelled workflow w"
    assert fake_client.cancelled == ["w"]


def test_dispatch_resume(fake_client):
    msg = dispatch_action(fake_client, {"action": "resume", "workflow_id": "w"})
    assert msg == "Resumed workflow w"
    assert fake_client.resumed == ["w"]


def test_dispatch_fork(fake_client):
    msg = dispatch_action(fake_client, {"action": "fork", "workflow_id": "w"})
    assert msg == "Forked workflow w -> w-fork"
    assert fake_client.forked == [("w", 0)]


# ---------------------------------------------------------------------------
# dispatch_action — authorization
# ---------------------------------------------------------------------------
def test_dispatch_respond_blocked_for_operator(fake_client):
    action = {"action": "respond", "workflow_id": "w", "topic": "t", "payload": {}}
    with pytest.raises(AuthorizationError) as exc:
        dispatch_action(fake_client, action, user=OPERATOR, policy=DEMO_POLICY)
    assert "omar" in str(exc.value)
    assert "respond" in str(exc.value)
    assert fake_client.sent == []  # nothing sent when denied


def test_dispatch_cancel_blocked_for_operator(fake_client):
    with pytest.raises(AuthorizationError):
        dispatch_action(
            fake_client,
            {"action": "cancel", "workflow_id": "w"},
            user=OPERATOR,
            policy=DEMO_POLICY,
        )
    assert fake_client.cancelled == []


def test_dispatch_cancel_blocked_for_anonymous(fake_client):
    with pytest.raises(AuthorizationError) as exc:
        dispatch_action(
            fake_client,
            {"action": "cancel", "workflow_id": "w"},
            user=None,
            policy=DEMO_POLICY,
        )
    assert "anonymous" in str(exc.value)


def test_dispatch_admin_can_manage(fake_client):
    dispatch_action(
        fake_client,
        {"action": "cancel", "workflow_id": "w"},
        user=ADMIN,
        policy=DEMO_POLICY,
    )
    assert fake_client.cancelled == ["w"]


def test_dispatch_refresh_allowed_for_anonymous_under_policy(fake_client):
    # refresh is always permitted, even with a policy and no user.
    assert (
        dispatch_action(
            fake_client, {"action": "refresh"}, user=None, policy=DEMO_POLICY
        )
        is None
    )


# ---------------------------------------------------------------------------
# enqueue_workflow
# ---------------------------------------------------------------------------
def test_enqueue_records_options_and_returns_id(fake_client):
    wid = enqueue_workflow(
        fake_client,
        "hitl_queue",
        "document_routing",
        "report.pdf",
        user=OPERATOR,
        policy=DEMO_POLICY,
        workflow_id="fixed-id",
    )
    assert wid == "fixed-id"
    assert len(fake_client.enqueued) == 1
    options, args = fake_client.enqueued[0]
    assert options["queue_name"] == "hitl_queue"
    assert options["workflow_name"] == "document_routing"
    assert options["workflow_id"] == "fixed-id"
    assert options["authenticated_user"] == "omar"
    assert options["authenticated_roles"] == ["operator"]
    assert args == ("report.pdf",)


def test_enqueue_generates_id_when_omitted(fake_client):
    wid = enqueue_workflow(
        fake_client, "q", "document_routing", user=OPERATOR, policy=DEMO_POLICY
    )
    assert wid  # a uuid was generated
    options, _ = fake_client.enqueued[0]
    assert options["workflow_id"] == wid


def test_enqueue_without_user_omits_auth_options(fake_client):
    # No user and no policy -> bypasses the UI gate, no auth stamping.
    enqueue_workflow(fake_client, "q", "document_routing", "x")
    options, _ = fake_client.enqueued[0]
    assert "authenticated_user" not in options
    assert "authenticated_roles" not in options


def test_enqueue_forwards_extra_options(fake_client):
    enqueue_workflow(
        fake_client,
        "q",
        "document_routing",
        user=ADMIN,
        policy=DEMO_POLICY,
        deduplication_id="dedup-1",
    )
    options, _ = fake_client.enqueued[0]
    assert options["deduplication_id"] == "dedup-1"


def test_enqueue_blocked_by_policy(fake_client):
    # An operator may not start the 'expense' workflow per DEMO_POLICY.
    with pytest.raises(AuthorizationError) as exc:
        enqueue_workflow(
            fake_client,
            "hitl_queue",
            "expense",
            10.0,
            "x@y.z",
            user=OPERATOR,
            policy=DEMO_POLICY,
        )
    assert "omar" in str(exc.value)
    assert "expense" in str(exc.value)
    assert fake_client.enqueued == []  # nothing enqueued when denied


def test_enqueue_blocked_for_anonymous(fake_client):
    with pytest.raises(AuthorizationError) as exc:
        enqueue_workflow(
            fake_client,
            "q",
            "document_routing",
            user=None,
            policy=DEMO_POLICY,
        )
    assert "anonymous" in str(exc.value)
    assert fake_client.enqueued == []
