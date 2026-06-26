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

import os
import time
from typing import Any

import streamlit as st
import workflows as wf
from dbos import DBOSClient
from demo_auth import AUTH_CONFIG, POLICY

from streamlit_dbos import (
    AuthorizationError,
    dbos_workflow_panel,
    dispatch_action,
    enqueue_workflow,
    hitl_request,
    list_workflow_dicts,
    login,
    logout,
)

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------
# After enqueuing or answering a workflow we pause briefly before rerunning, so
# the separately-running worker has a moment to dequeue / advance and publish
# fresh HITL state. Overridable via env for slower/faster backends; a malformed
# value falls back to the default rather than crashing the console at startup.
_DEFAULT_SETTLE_DELAY = 0.3
try:
    SETTLE_DELAY_SECONDS: float = float(
        os.environ.get("DBOS_DEMO_SETTLE_DELAY", _DEFAULT_SETTLE_DELAY)
    )
except ValueError:
    SETTLE_DELAY_SECONDS = _DEFAULT_SETTLE_DELAY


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
# Authentication gate — identify the operator before showing the console.
# ---------------------------------------------------------------------------
st.set_page_config(page_title="DBOS Workflow Panel", page_icon="🛠️", layout="centered")

user = login(AUTH_CONFIG)
if user is None:
    st.info(
        "Demo logins — **alice**/`approver` (approver), **omar**/`operator` "
        "(operator), **root**/`admin` (admin)."
    )
    st.stop()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def collect_pending(workflow_dicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build HITL request dicts for every workflow currently blocked on input."""
    pending: list[dict[str, Any]] = []
    for w in workflow_dicts:
        if w["status"] != "PENDING":
            continue
        # Non-blocking read of the workflow's advertised HITL state. A failed
        # read (e.g. transient DB hiccup) shouldn't crash the whole console, so
        # skip that workflow this rerun rather than raising.
        try:
            state = client.get_event(w["id"], wf.STATUS_KEY, timeout_seconds=0)
        except Exception as exc:  # pragma: no cover - runtime/DB error
            st.error(f"Could not read HITL state for workflow {w['id']}: {exc}")
            continue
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
st.title("🛠️ DBOS workflows with human-in-the-loop")
st.caption(
    "This console talks to a running DBOS worker via DBOSClient. Start a "
    "workflow, then approve / choose / fill the form below — each workflow "
    "blocks durably in the worker until you respond."
)

with st.sidebar:
    st.header(f"👤 {user.label}")
    st.caption("Roles: " + (", ".join(user.roles) or "none"))
    if st.button("Log out", use_container_width=True):
        logout()
        st.rerun()

    st.divider()
    st.subheader("Start a workflow")
    st.caption("Enqueued onto the worker via DBOSClient, stamped with your identity.")
    for label, (workflow_name, args) in wf.DEMO_WORKFLOWS.items():
        allowed = POLICY.can_start(user, workflow_name)
        if st.button(
            label,
            use_container_width=True,
            disabled=not allowed,
            help=None if allowed else "Your role can't start this workflow",
        ):
            # enqueue_workflow checks the policy and attaches the operator's
            # identity/roles so DBOS-native @required_roles is enforced too.
            try:
                enqueue_workflow(
                    client,
                    wf.QUEUE_NAME,
                    workflow_name,
                    *args,
                    user=user,
                    policy=POLICY,
                )
            except AuthorizationError as exc:
                st.error(str(exc))
            except Exception as exc:  # pragma: no cover - runtime/DB error
                st.error(f"Could not start '{label}': {exc}")
            else:
                time.sleep(
                    SETTLE_DELAY_SECONDS
                )  # let the worker dequeue + publish HITL
                st.rerun()

# Pull the latest workflow state and HITL prompts via the client. If the worker
# / system DB is unreachable, show an error instead of a raw traceback.
try:
    workflow_dicts: list[dict[str, Any]] = list_workflow_dicts(client, limit=50)
except Exception as exc:  # pragma: no cover - runtime/DB error
    st.error(
        "Could not list workflows from the DBOS system database. Is the worker "
        f"(python example/worker.py) still running?\n\nDetails: {exc}"
    )
    st.stop()
pending = collect_pending(workflow_dicts)

# The panel derives which controls to show from the user's roles via `policy`.
action = dbos_workflow_panel(
    workflow_dicts,
    pending,
    title="Workflows",
    user=user,
    policy=POLICY,
    key="dbos_panel",
)

# Apply the operator's action, deduping on the nonce so a single click is
# applied exactly once across reruns. dispatch_action re-checks the policy
# server-side (defense in depth) and stamps the actor onto HITL responses.
if action and action.get("nonce") != st.session_state.get("_last_nonce"):
    st.session_state["_last_nonce"] = action.get("nonce")
    try:
        msg = dispatch_action(client, action, user=user, policy=POLICY)
        if msg:
            st.toast(msg)
    except AuthorizationError as exc:
        st.error(str(exc))
    except Exception as exc:  # pragma: no cover - runtime/DB error
        st.error(f"Could not apply action: {exc}")
    time.sleep(SETTLE_DELAY_SECONDS)  # give the worker a moment to advance the workflow
    st.rerun()
