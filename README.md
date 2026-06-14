# streamlit-dbos

[![CI](https://github.com/neelneelpurk/streamlit-dbos/actions/workflows/ci.yml/badge.svg)](https://github.com/neelneelpurk/streamlit-dbos/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.9%20%7C%203.10%20%7C%203.11%20%7C%203.12-blue.svg)](https://www.python.org/downloads/)
[![PyPI](https://img.shields.io/pypi/v/streamlit-dbos.svg)](https://pypi.org/project/streamlit-dbos/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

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
- **Authentication & authorization** — optional, native. A pluggable login
  (built-in credentials *or* Streamlit's OIDC `st.login`) plus a role-based
  policy that gates UI controls **and** feeds DBOS's own
  `@DBOS.required_roles` RBAC by stamping the operator's identity onto each
  enqueued workflow.
- **Theme-aware** — adapts to Streamlit's light/dark theme.
- **Helper functions** that bridge the component to DBOS: serialize
  `WorkflowStatus`/`StepInfo` into the panel's JSON, and dispatch the panel's
  actions (`send` / `cancel` / `resume` / `fork`) back onto DBOS.

## Install

```bash
pip install -r requirements.txt   # streamlit + dbos
# or, to install the component itself:
pip install -e .

# developer install — pytest / ruff / mypy / dbos for tests + linting
pip install -e ".[dev]"
```

A virtualenv is recommended so the install stays isolated from system packages.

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

### `dbos_workflow_panel(workflows, pending=None, *, title="DBOS Workflows", show_completed=True, allow_manage=True, allow_respond=True, user=None, policy=None, key=None)`

Renders the panel. Pass `user` (a `User`) to show who's signed in, and `policy`
(a `Policy`) to derive which controls to show from the operator's roles.
Returns `None` until the operator interacts, then the most recent **action
dict**. Every action carries a monotonically increasing `nonce` so you can
dedupe across Streamlit reruns:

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

### `enqueue_workflow(client, queue_name, workflow_name, *args, user=None, policy=None, workflow_id=None, **enqueue_options)`

Enqueue a workflow by name. When `user` is given, its identity/roles are stamped
onto the workflow (`authenticated_user` / `authenticated_roles`) so DBOS-native
`@DBOS.required_roles` is enforced by the worker. When `policy` is given, raises
`AuthorizationError` if `user` may not start `workflow_name`. Returns the new
workflow id.

### `dispatch_action(client, action, *, user=None, policy=None)`

Apply a returned action onto DBOS via `client`. `respond` →
`client.send(workflow_id, payload, topic)`; `cancel`/`resume`/`fork` → the
matching `client.*_workflow`. When `user` + `policy` are given, authorizes the
action first (raising `AuthorizationError`) and stamps the actor onto HITL
responses. Returns a short status string (or `None` for no-ops). **Dedupe on
`nonce` before calling** so one click isn't applied repeatedly across reruns.

### Auth — `login(config)`, `logout()`, `current_user()`, `verify_credentials(config, username, password)`, `AuthConfig`, `Policy`, `User`, `AuthorizationError`

See [Authentication & authorization](#authentication--authorization) above.
`login(AuthConfig)` renders the login UI and returns the `User` (or `None`);
`Policy` has `can_start(user, name)`, `can_respond(user)`, `can_manage(user)`
and `can(user, action)`.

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

## Authentication & authorization

Auth is **opt-in**. If you want to gate the console, wire up the two cooperating
layers in `streamlit_dbos.auth`.

**1. Authenticate** — identify the operator. Two backends:

```python
from streamlit_dbos import AuthConfig, login

# (a) built-in credentials (no identity provider needed)
auth = AuthConfig(backend="credentials", users={
    "alice": {"password": "…", "roles": ["approver"], "name": "Alice"},
    # passwords may instead be sha256 hashes via "password_hash"
})

# (b) Streamlit-native OpenID Connect (st.login / st.user)
auth = AuthConfig(backend="oidc", oidc_roles_claim="roles",
                  oidc_username_claim="email", default_roles=["operator"])

user = login(auth)          # renders the login UI; caches the User in session
if user is None:
    st.stop()               # not signed in yet
```

**2. Authorize** — a role-based `Policy`:

```python
from streamlit_dbos import Policy

policy = Policy(
    start={"expense_approval": ["approver"], "*": ["operator", "approver"]},
    respond=["approver"],          # who can answer HITL prompts
    manage=["admin"],              # who can cancel / resume / fork
    admin_roles=["admin"],         # bypass everything
)
```

The policy is enforced in **three** places (defense in depth):

- **UI gating** — `dbos_workflow_panel(..., user=user, policy=policy)` hides the
  HITL controls / management buttons the operator's roles don't permit, and
  shows who's signed in.
- **Server-side checks** — `enqueue_workflow(...)` and
  `dispatch_action(..., user=user, policy=policy)` raise `AuthorizationError`
  if the operator isn't allowed (so a tampered frontend can't bypass them).
  `dispatch_action` also stamps the actor (`_actor` / `_roles`) onto HITL
  responses for an audit trail.
- **DBOS-native RBAC** — `enqueue_workflow` attaches the operator's identity to
  the workflow (`authenticated_user` / `authenticated_roles`). The worker
  restores that context, so a workflow decorated with
  `@DBOS.required_roles([...])` is enforced **at execution time** — even if a
  workflow is enqueued out-of-band, the worker refuses to run its body for an
  under-privileged identity.

```python
# in the worker (workflows.py)
@DBOS.workflow(name="expense_approval")
@DBOS.required_roles(["approver", "admin"])      # enforced by the worker
def expense_approval(amount, submitter): ...

# in the Streamlit app
from streamlit_dbos import enqueue_workflow, dispatch_action, AuthorizationError
enqueue_workflow(client, "hitl_queue", "expense_approval", amount, submitter,
                 user=user, policy=policy)        # identity-stamped enqueue
try:
    dispatch_action(client, action, user=user, policy=policy)
except AuthorizationError as exc:
    st.error(str(exc))
```

See [`example/demo_auth.py`](example/demo_auth.py) for a complete config (three
roles: operator / approver / admin) and [`example/app.py`](example/app.py) for
the wiring.

## Developing the frontend

The frontend is a React + TypeScript app under `streamlit_dbos/frontend`. It is
built with [Create React App](https://create-react-app.dev) (`react-scripts`),
which is in maintenance mode.

```bash
cd streamlit_dbos/frontend
npm install
npm start            # dev server on :3001
```

Type-checking and linting are also available — `npm run typecheck` (TypeScript)
and `npm run lint` (ESLint) — for catching errors before a build.

Then set `_RELEASE = False` in `streamlit_dbos/__init__.py` to load the live dev
server. To ship, build and flip `_RELEASE` back to `True`:

```bash
npm run build        # emits streamlit_dbos/frontend/build
```

## Tests

The test suite lives under [`tests/`](tests/) and runs with `pytest`. Install
the dev extras, then run the fast suite:

```bash
pip install -e ".[dev]"          # pytest / ruff / mypy / dbos
pytest                           # fast pure-logic auth/policy unit tests
```

A headless end-to-end test (marked `integration`) spawns the real worker process
and drives it purely through a `DBOSClient` (SQLite, no browser), exercising the
full lifecycle — enqueue → observe → HITL handshake → dispatch → cancel — plus
the auth layers (UI-side policy gating, DBOS-native `@required_roles` blocking,
identity stamping):

```bash
pytest -m integration            # end-to-end (spawns the worker)
```

## Production deployment

The demo runs everything on one host against SQLite. For a real deployment:

- **Use Postgres, not SQLite.** Point `DBOS_SYSTEM_DATABASE_URL` at a Postgres
  instance so the worker and *every* Streamlit replica share one system
  database. SQLite is single-host only.
- **Run the worker as a managed, long-running service** (systemd unit or a
  container) that stays up independently of Streamlit. It owns workflow
  execution; Streamlit only observes and drives it.
- **Scale Streamlit horizontally.** The app is a stateless `DBOSClient` against
  the system DB, so you can run as many Streamlit replicas as you need behind a
  load balancer — they all see and drive the same workflows.
- **Don't store plaintext passwords.** Use `password_hash` (sha256) with the
  `credentials` backend, or the `oidc` backend, and rely on the **three-layer**
  policy enforcement: UI gating, server-side checks in `dispatch_action` /
  `enqueue_workflow`, and DBOS-native `@DBOS.required_roles` at execution time.
- **Ship with `_RELEASE = True`** so the prebuilt frontend assets are served (no
  Node dev server in production).

## Notes & limitations

- **Start the worker first.** `DBOSClient` connects to an existing system
  database but does not run migrations — the worker's `DBOS.launch()` creates
  and migrates it. The Streamlit app shows a clear error and stops if it can't
  connect.
- **Database:** the demo uses DBOS's **SQLite** system database (no server
  needed), shared by the worker and the client via `DBOS_SYSTEM_DATABASE_URL`.
  SQLite is fine for a single-host demo (one worker + one or more local
  Streamlit processes); see [Production deployment](#production-deployment) for
  multi-host setups (Postgres).
- **Stable workflow names:** register workflows with `@DBOS.workflow(name=...)`
  so the client can `enqueue` them by string. Each enqueue uses a unique
  `workflow_id` (idempotency key) so it's safe across Streamlit reruns.
- **One client per process:** wrap `DBOSClient(...)` in `@st.cache_resource` so
  reruns reuse the same connection pool.

## Contributing

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) for the dev
setup, test, and lint workflow.

## Security

To report a vulnerability, see [SECURITY.md](SECURITY.md). Please do not open a
public issue for security reports.

## License

MIT — see [LICENSE](LICENSE).
