"""Headless end-to-end test of the streamlit-dbos helpers against a real DBOS
runtime (no browser / Streamlit server). Exercises: launch, start_workflow,
serialize_workflow, list_workflow_dicts, the HITL set_event/recv handshake, and
dispatch_action for both 'respond' and 'cancel'."""

import os
import sys
import tempfile
import time

from dbos import DBOS, DBOSConfig, SetWorkflowID

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from streamlit_dbos import (  # noqa: E402
    dispatch_action,
    hitl_request,
    list_workflow_dicts,
    serialize_workflow,
)

APPROVAL_TOPIC = "decision"
STATUS_KEY = "hitl"


@DBOS.step()
def record(detail: str) -> str:
    return detail


@DBOS.workflow()
def approval_wf(amount: float) -> str:
    record(f"validate {amount}")
    DBOS.set_event(STATUS_KEY, {"topic": APPROVAL_TOPIC, "type": "approval",
                               "title": f"Approve ${amount}?"})
    decision = DBOS.recv(APPROVAL_TOPIC, timeout_seconds=30)
    DBOS.set_event(STATUS_KEY, None)
    if decision and decision.get("approved"):
        record("payout")
        return f"APPROVED {amount}"
    return f"REJECTED {amount}"


def main() -> int:
    tmp = tempfile.mkdtemp()
    config: DBOSConfig = {
        "name": "smoke",
        "system_database_url": f"sqlite:///{tmp}/smoke.sqlite",
        "run_admin_server": False,
    }
    DBOS(config=config)
    DBOS.launch()

    # 1. Start a workflow that will block on recv()
    wid = "wf-smoke-1"
    with SetWorkflowID(wid):
        handle = DBOS.start_workflow(approval_wf, 248.5)
    assert handle.workflow_id == wid

    # 2. Wait for it to reach recv() and publish its HITL state
    state = None
    for _ in range(50):
        state = DBOS.get_event(wid, STATUS_KEY, timeout_seconds=0)
        if state:
            break
        time.sleep(0.1)
    assert state and state["type"] == "approval", f"no HITL state: {state}"
    print("[ok] workflow published HITL state:", state["title"])

    # 3. Serialize via list_workflow_dicts and check the panel-facing shape
    dicts = list_workflow_dicts(limit=10)
    wf = next(d for d in dicts if d["id"] == wid)
    assert wf["status"] == "PENDING", wf["status"]
    assert wf["name"].endswith("approval_wf")
    assert any(s["function_name"] for s in wf["steps"]), "expected at least one step"
    print(f"[ok] serialized workflow: status={wf['status']} steps={len(wf['steps'])}")

    # 4. Build a HITL request dict (what the example feeds to the panel)
    req = hitl_request(wid, APPROVAL_TOPIC, type="approval", title=state["title"])
    assert req["workflow_id"] == wid and req["type"] == "approval"

    # 5. Simulate the operator clicking Approve -> dispatch_action sends it
    action = {"action": "respond", "nonce": 1, "workflow_id": wid,
              "topic": APPROVAL_TOPIC, "response_type": "approval",
              "payload": {"approved": True}}
    msg = dispatch_action(action)
    print("[ok] dispatch_action(respond):", msg)

    # 6. The workflow should now complete with APPROVED
    result = handle.get_result()
    assert result == "APPROVED 248.5", result
    print("[ok] workflow result:", result)

    # 7. Verify serialization of a completed workflow (output populated)
    final = serialize_workflow(DBOS.get_workflow_status(wid),
                               DBOS.list_workflow_steps(wid))
    assert final["status"] == "SUCCESS", final["status"]
    assert final["output"] == "APPROVED 248.5"
    print("[ok] completed workflow serialized: output=", final["output"])

    # 8. Exercise cancel on a second, still-blocked workflow
    wid2 = "wf-smoke-2"
    with SetWorkflowID(wid2):
        DBOS.start_workflow(approval_wf, 10.0)
    for _ in range(50):
        if DBOS.get_event(wid2, STATUS_KEY, timeout_seconds=0):
            break
        time.sleep(0.1)
    cancel_msg = dispatch_action({"action": "cancel", "nonce": 2, "workflow_id": wid2})
    print("[ok] dispatch_action(cancel):", cancel_msg)
    assert DBOS.get_workflow_status(wid2).status == "CANCELLED"

    print("\nALL CHECKS PASSED ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
