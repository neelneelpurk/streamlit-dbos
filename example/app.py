"""Demo Streamlit app for the ``streamlit-dbos`` component.

This app does **not** run a DBOS runtime. Instead it connects to a separately
running DBOS worker (``worker.py``) using a :class:`dbos.DBOSClient`, and uses
the client to:

- **enqueue** workflows by name onto the shared queue,
- **observe** workflow status / steps and any pending human-in-the-loop prompt,
- **deliver** the operator's decision back to the waiting workflow.

The workflows themselves are defined in ``workflows.py`` and executed by the
worker, so they keep running (durably) regardless of Streamlit reruns.

Run it::

    # terminal 1 — the DBOS application that executes workflows
    python example/worker.py

    # terminal 2 — the Streamlit operator console (this file)
    streamlit run example/app.py
"""

import time
import uuid

import streamlit as st
from dbos import DBOSClient, EnqueueOptions

from streamlit_dbos import (
    dbos_workflow_panel,
    dispatch_action,
    hitl_request,
    list_workflow_dicts,
)

import workflows as wf


# ---------------------------------------------------------------------------
# A single DBOSClient per Streamlit server process, connected to the worker's
# system database. Cached so reruns reuse the same connection pool.
# ---------------------------------------------------------------------------
@st.cache_resource
def get_client() -> DBOSClient:
    return DBOSClient(system_database_url=wf.SYSTEM_DATABASE_URL)


try:
    client = get_client()
except Exception as exc:  # pragma: no cover - connection / worker-not-started
    st.error(
        "Could not connect to the DBOS system database. Start the worker first:\n\n"
        "    python example/worker.py\n\n"
        f"Details: {exc}"
    )
    st.stop()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def collect_pending(workflow_dicts):
    """Build HITL request dicts for every workflow currently blocked on input."""
    pending = []
    for w in workflow_dicts:
        if w["status"] != "PENDING":
            continue
        # Non-blocking read of the workflow's advertised HITL state.
        state = client.get_event(w["id"], wf.STATUS_KEY, timeout_seconds=0)
        if not state:
            continue
        pending.append(
            hitl_request(
                w["id"],
                state.get("topic", wf.APPROVAL_TOPIC),
                type=state.get("type", "approval"),
                title=state.get("title"),
                description=state.get("description"),
                options=state.get("options"),
                fields=state.get("fields"),
            )
        )
    return pending


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------
st.set_page_config(page_title="DBOS Workflow Panel", page_icon="🛠️", layout="centered")
st.title("🛠️ DBOS workflows with human-in-the-loop")
st.caption(
    "This console talks to a running DBOS worker via DBOSClient. Start a "
    "workflow, then approve / choose / fill the form below — each workflow "
    "blocks durably in the worker until you respond."
)

with st.sidebar:
    st.header("Start a workflow")
    st.caption("Enqueued onto the worker via DBOSClient.enqueue().")
    for label, (workflow_name, args) in wf.DEMO_WORKFLOWS.items():
        if st.button(label, use_container_width=True):
            options: EnqueueOptions = {
                "queue_name": wf.QUEUE_NAME,
                "workflow_name": workflow_name,
                "workflow_id": str(uuid.uuid4()),
            }
            client.enqueue(options, *args)
            time.sleep(0.3)  # let the worker dequeue and publish HITL state
            st.rerun()

# Pull the latest workflow state and HITL prompts via the client.
workflow_dicts = list_workflow_dicts(client, limit=50)
pending = collect_pending(workflow_dicts)

action = dbos_workflow_panel(
    workflow_dicts,
    pending,
    title="Workflows",
    key="dbos_panel",
)

# Apply the operator's action, deduping on the nonce so a single click is
# applied exactly once across reruns.
if action and action.get("nonce") != st.session_state.get("_last_nonce"):
    st.session_state["_last_nonce"] = action.get("nonce")
    msg = dispatch_action(client, action)
    if msg:
        st.toast(msg)
    time.sleep(0.3)  # give the worker a moment to advance the workflow
    st.rerun()
