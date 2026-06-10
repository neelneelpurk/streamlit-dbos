# streamlit-dbos

A **bidirectional [Streamlit](https://streamlit.io) custom component** for
visualizing and driving [DBOS](https://dbos.dev) durable workflows — with
first-class **human-in-the-loop (HITL)** support.

It renders a live panel of your DBOS workflows (status badges + step
timelines), surfaces any workflow that is *blocked waiting on a human*, and
sends the operator's decision back into the running workflow.

```
┌──────────────────────────────────────────────┐
│ Workflows                            ⟳ Refresh │
│                                                │
│  ⚠ Action required        wf-3f9a…             │
│  Approve $248.50 expense?                       │
│  Submitted by alex@corp.com.                    │
│        [ ✓ Approve ]   [ ✕ Reject ]            │
│                                                │
│  ▸ expense_approval   [Running]  wf-3f9a…      │
│  ▸ document_routing   [Success]  wf-1b22…      │
└──────────────────────────────────────────────┘
```

## Why

DBOS workflows are *durable*: a workflow can call `DBOS.recv(...)` and block —
durably, surviving restarts — until a human sends a decision with
`DBOS.send(...)`. That's a perfect backend for human-in-the-loop approvals, but
it needs a UI. This component is that UI: drop it into any Streamlit app and get
an interactive operator console for your workflows.

## Features

- **Workflow list** with status badges (Running / Enqueued / Success / Error /
  Cancelled) and expandable **step timelines**.
- **HITL action cards** rendered for workflows blocked on input, in four flavors:
  - `approval` — Approve / Reject buttons
  - `choice` — one button per option
  - `text` — a free-text response box
  - `form` — a set of typed fields (text / number / textarea / select / checkbox)
- **Workflow management** — cancel, resume, and fork buttons.
- **Theme-aware** — adapts to Streamlit's light/dark theme.
- **Helper functions** that bridge the component to DBOS: serialize
  `WorkflowStatus`/`StepInfo` into the panel's JSON, and dispatch the panel's
  actions (`send` / `cancel` / `resume` / `fork`) back onto DBOS.

## Install

```bash
pip install -r requirements.txt   # streamlit + dbos
# or, to install the component itself:
pip install -e .
```

The package ships with the frontend prebuilt (`streamlit_dbos/frontend/build`),
so no Node toolchain is required to *use* it.

## Quickstart

```python
import streamlit as st
from dbos import DBOS, DBOSConfig, SetWorkflowID
from streamlit_dbos import dbos_workflow_panel, list_workflow_dicts, dispatch_action, hitl_request

APPROVAL = "decision"

@DBOS.workflow()
def expense_approval(amount: float):
    # advertise that we need a human decision...
    DBOS.set_event("hitl", {"topic": APPROVAL, "type": "approval",
                            "title": f"Approve ${amount}?"})
    decision = DBOS.recv(APPROVAL, timeout_seconds=3600)   # blocks durably
    DBOS.set_event("hitl", None)
    return "approved" if decision and decision["approved"] else "rejected"

# Launch DBOS exactly once per process (cached across Streamlit reruns).
@st.cache_resource
def init():
    DBOS(config={"name": "demo", "system_database_url": "sqlite:///demo.sqlite",
                 "run_admin_server": False})
    DBOS.launch()
init()

if st.button("Start expense approval"):
    with SetWorkflowID(str(__import__("uuid").uuid4())):
        DBOS.start_workflow(expense_approval, 248.50)

# Pull workflows + any pending HITL prompts, render the panel.
workflows = list_workflow_dicts(limit=50)
pending = [
    hitl_request(w["id"], **DBOS.get_event(w["id"], "hitl", timeout_seconds=0))
    for w in workflows
    if w["status"] == "PENDING" and DBOS.get_event(w["id"], "hitl", timeout_seconds=0)
]
action = dbos_workflow_panel(workflows, pending, key="panel")

# Apply the operator's action (deduping on nonce so one click = one effect).
if action and action.get("nonce") != st.session_state.get("_nonce"):
    st.session_state["_nonce"] = action["nonce"]
    dispatch_action(action)   # send()/cancel()/resume()/fork() onto DBOS
    st.rerun()
```

A complete, runnable demo with three different HITL patterns (approval, choice,
form) lives in [`example/app.py`](example/app.py):

```bash
streamlit run example/app.py
```

## API

### `dbos_workflow_panel(workflows, pending=None, *, title="DBOS Workflows", show_completed=True, allow_manage=True, key=None)`

Renders the panel. Returns `None` until the operator interacts, then the most
recent **action dict**. Every action carries a monotonically increasing `nonce`
so you can dedupe across Streamlit reruns:

| action | payload shape |
| --- | --- |
| `respond` | `{action, nonce, workflow_id, topic, response_type, payload}` |
| `cancel` / `resume` / `fork` | `{action, nonce, workflow_id}` |
| `refresh` | `{action, nonce}` |

For `respond`, the `payload` depends on the HITL `type`: `{"approved": bool}`
(approval), `{"choice": str}` (choice), `{"text": str}` (text), or a dict keyed
by field name (form).

### `hitl_request(workflow_id, topic, *, type="approval", title=None, description=None, options=None, fields=None)`

Builds a pending-request dict for `pending=`. `type` ∈
`approval | choice | text | form`.

### `serialize_workflow(status, steps=None)` / `list_workflow_dicts(*, status=None, name=None, limit=50, with_steps=True, sort_desc=True)`

Serialize DBOS `WorkflowStatus` (+ `StepInfo`) objects into the panel's JSON.
`list_workflow_dicts` is a convenience wrapper over `DBOS.list_workflows` +
`DBOS.list_workflow_steps`.

### `dispatch_action(action)`

Apply a returned action onto DBOS. `respond` →
`DBOS.send(workflow_id, payload, topic)`; `cancel`/`resume`/`fork` → the
matching `DBOS.*_workflow`. Returns a short status string (or `None` for
no-ops). **Dedupe on `nonce` before calling** so one click isn't applied
repeatedly across reruns.

## How HITL works

```
   Streamlit (operator)                 DBOS workflow (background thread)
   ─────────────────────                ────────────────────────────────
                                        set_event("hitl", {...})  ── advertises prompt
   get_event(id,"hitl",0) ◀──────────── (panel shows the action card)
   click Approve
   dispatch_action(...)
     └─ DBOS.send(id, payload, topic) ─▶ recv(topic) returns payload  ── workflow resumes
                                        → runs remaining durable steps
   list_workflow_dicts() ◀───────────── status becomes SUCCESS
```

The workflow blocks **durably** in its own background thread — Streamlit reruns
never kill an in-flight workflow, and a crash/restart resumes it from the last
completed step. The UI thread only ever does non-blocking
`get_event(..., timeout_seconds=0)` polls, so it stays responsive.

## Developing the frontend

The frontend is a React + TypeScript app under `streamlit_dbos/frontend`.

```bash
cd streamlit_dbos/frontend
npm install
npm start            # dev server on :3001
```

Then set `_RELEASE = False` in `streamlit_dbos/__init__.py` to load the live dev
server. To ship, build and flip `_RELEASE` back to `True`:

```bash
npm run build        # emits streamlit_dbos/frontend/build
```

## Tests

A headless end-to-end test (real DBOS runtime, SQLite, no browser) exercises the
full lifecycle — launch → start → serialize → HITL handshake → dispatch:

```bash
python example/smoke_test.py
```

## Notes & limitations

- **Database:** the demo uses DBOS's embedded **SQLite** system database (no
  server needed). For multi-replica / production deployments, point
  `system_database_url` at Postgres.
- **Single launch:** call `DBOS()` + `DBOS.launch()` exactly once per process —
  wrap it in `@st.cache_resource` (as the example does) so Streamlit reruns
  don't re-launch it.
- **Idempotency:** start workflows under `SetWorkflowID(...)` so a Streamlit
  rerun that re-issues `start_workflow` attaches to the existing workflow
  instead of starting a duplicate.

## License

MIT — see [LICENSE](LICENSE).
