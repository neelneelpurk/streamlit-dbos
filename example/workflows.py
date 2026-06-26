"""Shared DBOS workflow definitions for the streamlit-dbos demo.

This module is imported by BOTH:

- ``worker.py`` — the DBOS *application* process. It launches the DBOS runtime,
  which drains ``QUEUE`` and durably executes the workflows defined here.
- ``app.py`` — the Streamlit UI, which connects with a ``DBOSClient`` and only
  *enqueues / observes / messages* these workflows by name. The UI never
  launches a DBOS runtime itself.

Both processes talk to the same DBOS system database (``SYSTEM_DATABASE_URL``).
"""

import os
from typing import Any

from dbos import DBOS, Queue

# ---------------------------------------------------------------------------
# Shared configuration — both the worker and the client use these.
# ---------------------------------------------------------------------------
APP_NAME = "streamlit_dbos_demo"

# A single system database shared by the worker and the Streamlit client.
# SQLite (the default) needs no server; for multi-host deployments point this
# at Postgres instead, e.g. postgresql://user:pass@host:5432/dbos.
SYSTEM_DATABASE_URL = os.environ.get(
    "DBOS_SYSTEM_DATABASE_URL",
    f"sqlite:///{os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dbos_demo.sqlite')}",
)

# The queue the client enqueues onto and the worker drains.
QUEUE_NAME = "hitl_queue"
QUEUE = Queue(QUEUE_NAME)

# HITL wiring: the topic workflows recv() on, and the event key they use to
# advertise the prompt the UI should render.
APPROVAL_TOPIC = "decision"
STATUS_KEY = "hitl"

# Stable workflow names so the client can enqueue them by string.
WF_EXPENSE = "expense_approval"
WF_ROUTING = "document_routing"
WF_ONBOARDING = "onboarding"

# Roles used by the demo (see app.py for the matching users + policy).
ROLE_APPROVER = "approver"
ROLE_OPERATOR = "operator"
ROLE_ADMIN = "admin"


# ---------------------------------------------------------------------------
# Steps + workflows
# ---------------------------------------------------------------------------
@DBOS.step()
def _record(kind: str, detail: str) -> str:
    """A trivial durable step (stands in for real side-effecting work).

    Each call is checkpointed by DBOS, so on recovery completed steps are not
    re-run. Returns a human-readable ``"<kind>: <detail>"`` summary.
    """
    return f"{kind}: {detail}"


@DBOS.workflow(name=WF_EXPENSE)
@DBOS.required_roles([ROLE_APPROVER, ROLE_ADMIN])
def expense_approval(amount: float, submitter: str) -> str:
    """Human-in-the-loop expense approval.

    Publishes an approval prompt via ``set_event`` then blocks on ``recv`` until
    an operator answers (or an hour elapses). Returns one of the ``APPROVED`` /
    ``REJECTED`` / ``TIMED OUT`` strings the UI and tests assert on.
    """
    # DBOS-native authorization: the worker restores the identity attached at
    # enqueue time, and raises DBOSNotAuthorizedError here unless the caller
    # holds the 'approver' or 'admin' role. Enforced even if the UI is bypassed.
    _record("validate", f"expense of ${amount:.2f} from {submitter}")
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
    DBOS.set_event(STATUS_KEY, None)  # clear the prompt
    if decision and decision.get("approved"):
        _record("payout", f"reimbursed {submitter}")
        return f"APPROVED — ${amount:.2f} reimbursed to {submitter}"
    if decision is None:
        return "TIMED OUT — no decision within an hour"
    return f"REJECTED — ${amount:.2f} expense from {submitter} denied"


@DBOS.workflow(name=WF_ROUTING)
def document_routing(doc_name: str) -> str:
    """Human-in-the-loop document routing.

    Advertises a ``choice`` prompt and waits for the operator to pick the owning
    team, then returns the ``ROUTED`` / ``TIMED OUT`` result string.
    """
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


@DBOS.workflow(name=WF_ONBOARDING)
def onboarding(candidate: str) -> str:
    """Human-in-the-loop onboarding.

    Advertises a multi-field ``form`` prompt and waits for the operator to fill
    in the starting details, then returns the ``ONBOARDED`` / ``TIMED OUT``
    result string.
    """
    _record("create-account", candidate)
    DBOS.set_event(
        STATUS_KEY,
        {
            "topic": APPROVAL_TOPIC,
            "type": "form",
            "title": f"Finalize onboarding for {candidate}",
            "description": "Fill in the starting details to complete onboarding.",
            "fields": [
                {
                    "name": "team",
                    "label": "Team",
                    "type": "select",
                    "options": ["Platform", "Growth", "Research"],
                },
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


# Maps the buttons in the UI to (workflow_name, args) for client enqueue.
DEMO_WORKFLOWS: dict[str, tuple[str, tuple[Any, ...]]] = {
    "Expense approval": (WF_EXPENSE, (248.50, "alex@corp.com")),
    "Document routing": (WF_ROUTING, ("Q3-roadmap.pdf",)),
    "Onboarding": (WF_ONBOARDING, ("Jordan Lee",)),
}
