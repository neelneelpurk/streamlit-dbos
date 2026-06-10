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

## Architecture

The Streamlit app is a **client**, not a DBOS runtime. It connects to a
separately-running DBOS application (the **worker**) through DBOS's
[`DBOSClient`](https://docs.dbos.dev/python/reference/client) — both talk to the
same DBOS **system database**.

```
   ┌────────────────────────┐         ┌──────────────────────────────┐
   │  Streamlit app (app.py)│         │  DBOS worker (worker.py)     │
   │  ───────────────────── │         │  ──────────────────────────  │
   │  DBOSClient            │         │  DBOS() + DBOS.launch()      │
   │   • enqueue()          │         │   • drains the queue         │
   │   • list_workflows()   │  ┌────┐ │   • durably runs workflows   │
   │   • get_event()        │◀▶│ DB │◀▶│   • set_event() / recv()     │
   │   • send()             │  └────┘ │                              │
   │   • cancel/resume/fork │  system │  (workflows.py defines them) │
   └────────────────────────┘   db    └──────────────────────────────┘
```

Why a client (instead of embedding DBOS in Streamlit)? The worker owns workflow
execution, so in-flight workflows keep running independent of Streamlit reruns,
restarts, or multiple browser sessions — and several Streamlit replicas can all
observe and drive the same workflows. The component package never imports or
launches a DBOS runtime; it just needs something with the `DBOSClient` method
surface.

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

**1. The worker** — defines workflows and runs the DBOS runtime
(`worker.py`, importing shared `workflows.py`):

```python
# workflows.py — imported by BOTH the worker and the Streamlit client
from dbos import DBOS, Queue

SYSTEM_DATABASE_URL = "sqlite:///dbos_demo.sqlite"
QUEUE = Queue("hitl_queue")
APPROVAL = "decision"

@DBOS.workflow(name="expense_approval")   # stable name so the client can enqueue it
def expense_approval(amount: float):
    DBOS.set_event("hitl", {"topic": APPROVAL, "type": "approval",
                            "title": f"Approve ${amount}?"})   # advertise the prompt
    decision = DBOS.recv(APPROVAL, timeout_seconds=3600)       # blocks durably
    DBOS.set_event("hitl", None)
    return "approved" if decision and decision["approved"] else "rejected"
```

```python
# worker.py
from dbos import DBOS
import workflows
DBOS(config={"name": "demo", "system_database_url": workflows.SYSTEM_DATABASE_URL,
             "run_admin_server": False})
DBOS.launch()
import threading; threading.Event().wait()   # run forever, draining the queue
```

**2. The Streamlit app** — a `DBOSClient`, no embedded runtime:

```python
import streamlit as st, uuid
from dbos import DBOSClient, EnqueueOptions
from streamlit_dbos import dbos_workflow_panel, list_workflow_dicts, dispatch_action, hitl_request
import workflows as wf

@st.cache_resource
def get_client():
    return DBOSClient(system_database_url=wf.SYSTEM_DATABASE_URL)
client = get_client()

if st.button("Start expense approval"):
    client.enqueue(EnqueueOptions(queue_name="hitl_queue",
                                  workflow_name="expense_approval",
                                  workflow_id=str(uuid.uuid4())), 248.50)

# Pull workflows + any pending HITL prompts via the client, render the panel.
workflows_ = list_workflow_dicts(client, limit=50)
pending = [
    hitl_request(w["id"], **client.get_event(w["id"], "hitl", timeout_seconds=0))
    for w in workflows_
    if w["status"] == "PENDING" and client.get_event(w["id"], "hitl", timeout_seconds=0)
]
action = dbos_workflow_panel(workflows_, pending, key="panel")

# Apply the operator's action (deduping on nonce so one click = one effect).
if action and action.get("nonce") != st.session_state.get("_nonce"):
    st.session_state["_nonce"] = action["nonce"]
    dispatch_action(client, action)   # send()/cancel()/resume()/fork() via the client
    st.rerun()
```

A complete, runnable demo with three different HITL patterns (approval, choice,
form) lives in [`example/`](example/):

```bash
# terminal 1 — the DBOS application that executes workflows
python example/worker.py

# terminal 2 — the Streamlit operator console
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

### `serialize_workflow(status, steps=None)` / `list_workflow_dicts(client, *, status=None, name=None, limit=50, with_steps=True, sort_desc=True)`

Serialize DBOS `WorkflowStatus` (+ `StepInfo`) objects into the panel's JSON.
`list_workflow_dicts` is a convenience wrapper over `client.list_workflows` +
`client.list_workflow_steps`. `client` is a `DBOSClient` (the static `DBOS`
class also works — it exposes the same methods).

### `dispatch_action(client, action)`

Apply a returned action onto DBOS via `client`. `respond` →
`client.send(workflow_id, payload, topic)`; `cancel`/`resume`/`fork` → the
matching `client.*_workflow`. Returns a short status string (or `None` for
no-ops). **Dedupe on `nonce` before calling** so one click isn't applied
repeatedly across reruns.

## How HITL works

```
   Streamlit app (DBOSClient)            DBOS worker (runs the workflow)
   ──────────────────────────            ──────────────────────────────
   enqueue(...) ──────────────────────▶  dequeues, starts workflow
                                         set_event("hitl", {...})  ── advertises prompt
   get_event(id,"hitl",0) ◀───────────  (panel shows the action card)
   click Approve
   dispatch_action(client, ...)
     └─ client.send(id, payload, topic) ▶ recv(topic) returns payload  ── resumes
                                         → runs remaining durable steps
   list_workflow_dicts(client) ◀───────  status becomes SUCCESS
```

The workflow blocks **durably** inside the worker — Streamlit reruns (or even a
restart of the Streamlit app) never kill an in-flight workflow, and a worker
crash/restart resumes it from the last completed step. The UI only ever does
non-blocking `client.get_event(..., timeout_seconds=0)` polls, so it stays
responsive.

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

A headless end-to-end test spawns the real worker process and drives it purely
through a `DBOSClient` (SQLite, no browser), exercising the full lifecycle —
enqueue → observe → HITL handshake → dispatch → cancel:

```bash
python example/smoke_test.py
```

## Notes & limitations

- **Start the worker first.** `DBOSClient` connects to an existing system
  database but does not run migrations — the worker's `DBOS.launch()` creates
  and migrates it. The Streamlit app shows a clear error and stops if it can't
  connect.
- **Database:** the demo uses DBOS's **SQLite** system database (no server
  needed), shared by the worker and the client via `DBOS_SYSTEM_DATABASE_URL`.
  SQLite is fine for a single-host demo (one worker + one or more local
  Streamlit processes). For multi-host / production deployments, point
  `DBOS_SYSTEM_DATABASE_URL` at Postgres so the worker and every Streamlit
  replica share one database.
- **Stable workflow names:** register workflows with `@DBOS.workflow(name=...)`
  so the client can `enqueue` them by string. Each enqueue uses a unique
  `workflow_id` (idempotency key) so it's safe across Streamlit reruns.
- **One client per process:** wrap `DBOSClient(...)` in `@st.cache_resource` so
  reruns reuse the same connection pool.

## License

MIT — see [LICENSE](LICENSE).
