"""Headless end-to-end test of the client+worker architecture.

Spawns the DBOS ``worker.py`` as a separate process, then drives it purely
through a :class:`dbos.DBOSClient` (exactly as the Streamlit app does):
enqueue -> observe via list_workflow_dicts -> read HITL prompt via get_event ->
respond via dispatch_action -> verify result. Also exercises cancel.

Run::

    python example/smoke_test.py
"""

import os
import subprocess
import sys
import tempfile
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # repo root, for `streamlit_dbos`
sys.path.insert(0, HERE)  # example dir, for `workflows`

from dbos import DBOSClient, EnqueueOptions  # noqa: E402

import workflows as wf  # noqa: E402
from streamlit_dbos import (  # noqa: E402
    dispatch_action,
    hitl_request,
    list_workflow_dicts,
    serialize_workflow,
)


def serialized_status(client, wid):
    """Serialize a single workflow by id (panel-facing shape)."""
    statuses = client.list_workflows(workflow_ids=[wid])
    if not statuses:
        return None
    return serialize_workflow(statuses[0], client.list_workflow_steps(wid))


def wait_for(predicate, timeout=20.0, interval=0.2):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


def main() -> int:
    tmp = tempfile.mkdtemp()
    db_url = f"sqlite:///{os.path.join(tmp, 'demo.sqlite')}"
    env = {**os.environ, "DBOS_SYSTEM_DATABASE_URL": db_url}

    # 1. Launch the worker (the DBOS application) as a separate process.
    worker = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "worker.py")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        # 2. Connect a client once the worker has created/migrated the system DB.
        client = wait_for(lambda: _try_connect(db_url), timeout=30)
        assert client is not None, "client could not connect (worker didn't start?)"
        print("[ok] DBOSClient connected to worker system DB")

        # 3. Enqueue an expense-approval workflow by name via the client.
        wid = str(uuid.uuid4())
        options: EnqueueOptions = {
            "queue_name": wf.QUEUE_NAME,
            "workflow_name": wf.WF_EXPENSE,
            "workflow_id": wid,
        }
        client.enqueue(options, 248.50, "alex@corp.com")
        print(f"[ok] enqueued {wf.WF_EXPENSE} as {wid}")

        # 4. Worker should dequeue, run it to recv(), and publish HITL state.
        state = wait_for(
            lambda: client.get_event(wid, wf.STATUS_KEY, timeout_seconds=0)
        )
        assert state and state["type"] == "approval", f"no HITL state: {state}"
        print("[ok] worker published HITL prompt:", state["title"])

        # 5. Observe via the panel-facing serializer.
        dicts = list_workflow_dicts(client, limit=10)
        entry = next(d for d in dicts if d["id"] == wid)
        assert entry["status"] == "PENDING", entry["status"]
        assert entry["name"] == wf.WF_EXPENSE, entry["name"]
        assert any(s["function_name"] for s in entry["steps"])
        print(f"[ok] observed via client: status={entry['status']} "
              f"steps={len(entry['steps'])}")

        req = hitl_request(wid, wf.APPROVAL_TOPIC, type="approval",
                           title=state["title"])
        assert req["workflow_id"] == wid

        # 6. Operator approves -> dispatch_action sends via the client.
        action = {"action": "respond", "nonce": 1, "workflow_id": wid,
                  "topic": wf.APPROVAL_TOPIC, "response_type": "approval",
                  "payload": {"approved": True}}
        print("[ok] dispatch_action(respond):", dispatch_action(client, action))

        # 7. Worker resumes and completes the workflow.
        result = client.retrieve_workflow(wid).get_result()
        assert result == "APPROVED — $248.50 reimbursed to alex@corp.com", result
        print("[ok] workflow result:", result)

        final = wait_for(
            lambda: _completed(serialized_status(client, wid))
        )
        assert final and final["status"] == "SUCCESS", final
        print("[ok] completed workflow serialized: output=", final["output"])

        # 8. Cancel a second, still-blocked workflow via the client.
        wid2 = str(uuid.uuid4())
        client.enqueue(
            {"queue_name": wf.QUEUE_NAME, "workflow_name": wf.WF_ROUTING,
             "workflow_id": wid2},
            "report.pdf",
        )
        wait_for(lambda: client.get_event(wid2, wf.STATUS_KEY, timeout_seconds=0))
        print("[ok] dispatch_action(cancel):",
              dispatch_action(client, {"action": "cancel", "nonce": 2,
                                       "workflow_id": wid2}))
        cancelled = wait_for(
            lambda: (serialized_status(client, wid2) or {}).get("status")
            == "CANCELLED"
        )
        assert cancelled, "workflow was not cancelled"
        print("[ok] second workflow cancelled")

        print("\nALL CHECKS PASSED ✅")
        return 0
    finally:
        worker.terminate()
        try:
            worker.wait(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()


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


if __name__ == "__main__":
    raise SystemExit(main())
