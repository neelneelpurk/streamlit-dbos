"""Headless end-to-end test of the client+worker architecture.

Spawns the DBOS ``worker.py`` as a separate process, then drives it purely
through a :class:`dbos.DBOSClient` (exactly as the Streamlit app does):
enqueue -> observe via list_workflow_dicts -> read HITL prompt via get_event ->
respond via dispatch_action -> verify result. Also exercises cancel and the
DBOS-native ``@required_roles`` enforcement.

This is the only test that needs a real DBOS runtime, so it is marked
``integration`` and skips if ``dbos`` is not installed.
"""

import os
import subprocess
import sys
import tempfile
import time
import uuid

import pytest

pytest.importorskip("dbos")

import workflows as wf  # noqa: E402
from dbos import DBOSClient  # noqa: E402
from demo_auth import AUTH_CONFIG, POLICY  # noqa: E402

from streamlit_dbos import (  # noqa: E402
    AuthorizationError,
    User,
    dispatch_action,
    enqueue_workflow,
    hitl_request,
    list_workflow_dicts,
    serialize_workflow,
    verify_credentials,
)

_EXAMPLE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "example"
)

APPROVER = User(username="alice", roles=[wf.ROLE_APPROVER, wf.ROLE_OPERATOR])
OPERATOR = User(username="omar", roles=[wf.ROLE_OPERATOR])
ADMIN = User(username="root", roles=[wf.ROLE_ADMIN])


def _serialized_status(client, wid):
    """Serialize a single workflow by id (panel-facing shape)."""
    statuses = client.list_workflows(workflow_ids=[wid])
    if not statuses:
        return None
    return serialize_workflow(statuses[0], client.list_workflow_steps(wid))


def _wait_for(predicate, timeout=20.0, interval=0.2):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


def _try_connect(db_url):
    try:
        c = DBOSClient(system_database_url=db_url)
        c.list_workflows(limit=1)  # force a real query
        return c
    except Exception:
        return None


def _completed(entry):
    if entry and entry["status"] in ("SUCCESS", "ERROR"):
        return entry
    return None


@pytest.mark.integration
def test_client_worker_lifecycle():
    tmp = tempfile.mkdtemp()
    db_url = f"sqlite:///{os.path.join(tmp, 'demo.sqlite')}"
    env = {**os.environ, "DBOS_SYSTEM_DATABASE_URL": db_url}

    # 1. Launch the worker (the DBOS application) as a separate process.
    worker = subprocess.Popen(
        [sys.executable, os.path.join(_EXAMPLE_DIR, "worker.py")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        # 2. Connect a client once the worker has created/migrated the system DB.
        client = _wait_for(lambda: _try_connect(db_url), timeout=30)
        assert client is not None, "client could not connect (worker didn't start?)"

        # 3. Enqueue an expense-approval workflow by name, stamped with the
        #    approver's identity (the workflow has @required_roles(approver)).
        wid = enqueue_workflow(
            client,
            wf.QUEUE_NAME,
            wf.WF_EXPENSE,
            248.50,
            "alex@corp.com",
            user=APPROVER,
            policy=POLICY,
            workflow_id=str(uuid.uuid4()),
        )

        # 4. Worker should dequeue, run it to recv(), and publish HITL state.
        state = _wait_for(
            lambda: client.get_event(wid, wf.STATUS_KEY, timeout_seconds=0)
        )
        assert state and state["type"] == "approval", f"no HITL state: {state}"

        # 5. Observe via the panel-facing serializer.
        dicts = list_workflow_dicts(client, limit=10)
        entry = next(d for d in dicts if d["id"] == wid)
        assert entry["status"] == "PENDING", entry["status"]
        assert entry["name"] == wf.WF_EXPENSE, entry["name"]
        assert any(s["function_name"] for s in entry["steps"])

        req = hitl_request(
            wid, wf.APPROVAL_TOPIC, type="approval", title=state["title"]
        )
        assert req["workflow_id"] == wid

        # 6. Approver approves -> dispatch_action authorizes + sends via client.
        action = {
            "action": "respond",
            "nonce": 1,
            "workflow_id": wid,
            "topic": wf.APPROVAL_TOPIC,
            "response_type": "approval",
            "payload": {"approved": True},
        }
        dispatch_action(client, action, user=APPROVER, policy=POLICY)

        # 7. Worker resumes and completes the workflow.
        result = client.retrieve_workflow(wid).get_result()
        assert result == "APPROVED — $248.50 reimbursed to alex@corp.com", result

        final = _wait_for(lambda: _completed(_serialized_status(client, wid)))
        assert final and final["status"] == "SUCCESS", final

        # 8. Operator starts a routing workflow; admin cancels it.
        wid2 = enqueue_workflow(
            client,
            wf.QUEUE_NAME,
            wf.WF_ROUTING,
            "report.pdf",
            user=OPERATOR,
            policy=POLICY,
            workflow_id=str(uuid.uuid4()),
        )
        _wait_for(lambda: client.get_event(wid2, wf.STATUS_KEY, timeout_seconds=0))

        # An operator may NOT manage (cancel) — policy blocks it UI-side.
        with pytest.raises(AuthorizationError):
            dispatch_action(
                client,
                {"action": "cancel", "nonce": 2, "workflow_id": wid2},
                user=OPERATOR,
                policy=POLICY,
            )

        # Admin may cancel.
        dispatch_action(
            client,
            {"action": "cancel", "nonce": 3, "workflow_id": wid2},
            user=ADMIN,
            policy=POLICY,
        )
        cancelled = _wait_for(
            lambda: (
                (_serialized_status(client, wid2) or {}).get("status") == "CANCELLED"
            )
        )
        assert cancelled, "workflow was not cancelled"

        # 9. DBOS-native RBAC (defense in depth). expense_approval is decorated
        #    with @DBOS.required_roles([approver, admin]).
        #    (a) enqueue_workflow's policy blocks an operator UI-side first.
        with pytest.raises(AuthorizationError):
            enqueue_workflow(
                client,
                wf.QUEUE_NAME,
                wf.WF_EXPENSE,
                10.0,
                "x@y.z",
                user=OPERATOR,
                policy=POLICY,
            )

        #    (b) Even bypassing the UI policy, the worker refuses to run the
        #        workflow body for an under-privileged identity: it never
        #        reaches SUCCESS and produces no output (the body never runs).
        wid3 = enqueue_workflow(
            client, wf.QUEUE_NAME, wf.WF_EXPENSE, 10.0, "x@y.z", user=OPERATOR
        )  # no policy -> bypass UI gate
        ran = _wait_for(
            lambda: (_serialized_status(client, wid3) or {}).get("status") == "SUCCESS",
            timeout=4,
        )
        entry = _serialized_status(client, wid3)
        assert not ran and entry["status"] != "SUCCESS", (
            f"unauthorized workflow should not run, got {entry['status']}"
        )
        assert entry["output"] is None, f"body ran unexpectedly: {entry['output']}"

        # 10. Credential verification (built-in auth backend).
        assert verify_credentials(AUTH_CONFIG, "alice", "approver") is not None
        assert verify_credentials(AUTH_CONFIG, "alice", "wrong") is None
        assert verify_credentials(AUTH_CONFIG, "ghost", "x") is None
        good = verify_credentials(AUTH_CONFIG, "alice", "approver")
        assert wf.ROLE_APPROVER in good.roles
    finally:
        worker.terminate()
        try:
            worker.wait(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()
