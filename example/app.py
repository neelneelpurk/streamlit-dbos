"""Demo Streamlit app for the ``streamlit-dbos`` component.

It launches an embedded DBOS runtime (SQLite system database — no server
needed) defining three durable workflows that each pause for human input, then
renders the ``dbos_workflow_panel`` component so you can drive them:

- **Expense approval** — blocks on an Approve / Reject decision.
- **Document routing** — blocks on a multiple-choice routing decision.
- **Onboarding** — blocks on a structured form.

Run with::

    pip install -r requirements.txt
    streamlit run example/app.py
"""

import os
import time
import uuid

import streamlit as st
from dbos import DBOS, DBOSConfig, SetWorkflowID

from streamlit_dbos import (
    dbos_workflow_panel,
    dispatch_action,
    hitl_request,
    list_workflow_dicts,
)

# ---------------------------------------------------------------------------
# DBOS workflow + step definitions
# ---------------------------------------------------------------------------
APPROVAL_TOPIC = "decision"
STATUS_KEY = "hitl"  # the event key each workflow uses to advertise HITL state


@DBOS.step()
def _record(kind: str, detail: str) -> str:
    """A trivial durable step (stands in for real side-effecting work)."""
    return f"{kind}: {detail}"


@DBOS.workflow()
def expense_approval(amount: float, submitter: str) -> str:
    _record("validate", f"expense of ${amount:.2f} from {submitter}")

    # Advertise that this workflow now needs a human decision.
    DBOS.set_event(
        STATUS_KEY,
        {
            "topic": APPROVAL_TOPIC,
            "type": "approval",
            "title": f"Approve ${amount:.2f} expense?",
            "description": f"Submitted by {submitter}. Reimburse this expense?",
        },
    )

    decision = DBOS.recv(APPROVAL_TOPIC, timeout_seconds=3600)
    DBOS.set_event(STATUS_KEY, None)  # clear the HITL prompt

    if decision and decision.get("approved"):
        _record("payout", f"reimbursed {submitter}")
        return f"APPROVED — ${amount:.2f} reimbursed to {submitter}"
    if decision is None:
        return "TIMED OUT — no decision within an hour"
    return f"REJECTED — ${amount:.2f} expense from {submitter} denied"


@DBOS.workflow()
def document_routing(doc_name: str) -> str:
    _record("ingest", doc_name)
    DBOS.set_event(
        STATUS_KEY,
        {
            "topic": APPROVAL_TOPIC,
            "type": "choice",
            "title": f"Where should '{doc_name}' go?",
            "description": "Pick the team that should own this document.",
            "options": ["Engineering", "Legal", "Finance", "Archive"],
        },
    )
    decision = DBOS.recv(APPROVAL_TOPIC, timeout_seconds=3600)
    DBOS.set_event(STATUS_KEY, None)
    if decision is None:
        return "TIMED OUT"
    team = decision.get("choice")
    _record("route", team)
    return f"ROUTED — '{doc_name}' sent to {team}"


@DBOS.workflow()
def onboarding(candidate: str) -> str:
    _record("create-account", candidate)
    DBOS.set_event(
        STATUS_KEY,
        {
            "topic": APPROVAL_TOPIC,
            "type": "form",
            "title": f"Finalize onboarding for {candidate}",
            "description": "Fill in the starting details to complete onboarding.",
            "fields": [
                {"name": "team", "label": "Team", "type": "select",
                 "options": ["Platform", "Growth", "Research"]},
                {"name": "level", "label": "Level", "type": "number", "default": 3},
                {"name": "remote", "label": "Remote?", "type": "checkbox"},
                {"name": "notes", "label": "Notes", "type": "textarea"},
            ],
        },
    )
    details = DBOS.recv(APPROVAL_TOPIC, timeout_seconds=3600)
    DBOS.set_event(STATUS_KEY, None)
    if details is None:
        return "TIMED OUT"
    _record("provision", str(details))
    return f"ONBOARDED — {candidate} joined {details.get('team')} (L{details.get('level')})"


# ---------------------------------------------------------------------------
# DBOS launch — exactly once per process, cached across Streamlit reruns
# ---------------------------------------------------------------------------
@st.cache_resource
def init_dbos() -> bool:
    config: DBOSConfig = {
        "name": "streamlit_dbos_demo",
        "system_database_url": os.environ.get(
            "DBOS_SYSTEM_DATABASE_URL", "sqlite:///dbos_demo.sqlite"
        ),
        "run_admin_server": False,  # avoid port conflicts across reruns
    }
    DBOS(config=config)
    DBOS.launch()
    return True


init_dbos()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
WORKFLOWS = {
    "Expense approval": lambda: expense_approval(248.50, "alex@corp.com"),
    "Document routing": lambda: document_routing("Q3-roadmap.pdf"),
    "Onboarding": lambda: onboarding("Jordan Lee"),
}


def collect_pending(workflows):
    """Build HITL request dicts for every workflow currently blocked on input."""
    pending = []
    for wf in workflows:
        if wf["status"] != "PENDING":
            continue
        # Non-blocking read of the workflow's advertised HITL state.
        state = DBOS.get_event(wf["id"], STATUS_KEY, timeout_seconds=0)
        if not state:
            continue
        pending.append(
            hitl_request(
                wf["id"],
                state.get("topic", APPROVAL_TOPIC),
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
    "Start a durable workflow, then approve / choose / fill the form in the "
    "panel below. Each workflow blocks durably in DBOS until you respond."
)

with st.sidebar:
    st.header("Start a workflow")
    for label, starter in WORKFLOWS.items():
        if st.button(label, use_container_width=True):
            with SetWorkflowID(str(uuid.uuid4())):
                DBOS.start_workflow(starter)
            time.sleep(0.2)  # let it reach its recv() and publish HITL state
            st.rerun()

# Pull the latest workflow state and HITL prompts.
workflows = list_workflow_dicts(limit=50)
pending = collect_pending(workflows)

action = dbos_workflow_panel(
    workflows,
    pending,
    title="Workflows",
    key="dbos_panel",
)

# Apply the operator's action, deduping on the nonce so a single click is
# applied exactly once across reruns.
if action and action.get("nonce") != st.session_state.get("_last_nonce"):
    st.session_state["_last_nonce"] = action.get("nonce")
    msg = dispatch_action(action)
    if msg:
        st.toast(msg)
    time.sleep(0.2)  # give the workflow a moment to advance
    st.rerun()
