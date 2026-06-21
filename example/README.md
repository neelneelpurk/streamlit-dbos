# streamlit-dbos example

A complete, runnable demo of the [`streamlit-dbos`](../README.md) component: a
Streamlit **operator console** that drives **durable DBOS workflows** with
human-in-the-loop (HITL) approval, choice, and form prompts.

## Architecture

The demo is split into a **worker** and a **client**, which talk to each other
only through a shared DBOS *system database*:

| File | Role |
| --- | --- |
| [`workflows.py`](workflows.py) | Shared workflow definitions (`expense_approval`, `document_routing`, `onboarding`). Imported by **both** processes. |
| [`worker.py`](worker.py) | The DBOS **application**. Launches the runtime, drains the `hitl_queue`, and durably executes the workflows. |
| [`app.py`](app.py) | The Streamlit **operator console** — a `DBOSClient`. Enqueues, observes, and answers workflows. It does **not** run a DBOS runtime. |
| [`demo_auth.py`](demo_auth.py) | Demo `AuthConfig` (three operators) + authorization `Policy`. |

Because the worker and the app are separate processes sharing one system
database, the workflows keep running durably regardless of Streamlit reruns —
they block in the worker until a human responds.

## Install

From the repository root, in a fresh virtual environment:

```bash
python3 -m venv .venv
. .venv/bin/activate                 # Windows: .venv\Scripts\activate
pip install -U pip

# Option A — runtime deps for the component + this example (streamlit + dbos):
pip install -r requirements.txt

# Option B — install the component itself (editable) with the example extras:
pip install -e ".[example]"
```

The component ships with its frontend prebuilt, so no Node toolchain is required
to *run* the demo.

## Run

The worker must be started **first** (it creates/migrates the system database),
then the Streamlit app in a second terminal:

```bash
# terminal 1 — the DBOS application that executes workflows
python example/worker.py

# terminal 2 — the Streamlit operator console
streamlit run example/app.py
```

Leave the worker running: it is what actually executes the workflows (and
resumes them once you answer a prompt). Stop it with `Ctrl+C`; it also handles
`SIGTERM` so it shuts down cleanly inside a container.

Then in the console:

1. Sign in with one of the demo logins below.
2. In the sidebar, **start a workflow** (your role determines which buttons are
   enabled).
3. The workflow blocks in the worker and advertises a HITL prompt; **approve /
   choose / fill the form** in the panel to advance it.

## Demo logins

These are **demo-only** illustration credentials — never ship plaintext
passwords like this in production.

| Username | Password   | Roles                | Can do |
| -------- | ---------- | -------------------- | --- |
| `alice`  | `approver` | approver, operator   | start any workflow (incl. expenses), answer HITL prompts |
| `omar`   | `operator` | operator             | start routing/onboarding, but **not** expenses or HITL responses |
| `root`   | `admin`    | admin                | everything, plus cancel / resume / fork workflows |

The authorization rules live in [`demo_auth.py`](demo_auth.py)
(`POLICY`), and expense approval is additionally guarded server-side by
DBOS-native `@DBOS.required_roles` on the workflow, so the worker refuses to run
it for an under-privileged identity even if the UI gate is bypassed.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `DBOS_SYSTEM_DATABASE_URL` | a local `dbos_demo.sqlite` next to `workflows.py` | The system database shared by the worker and the app. Both processes **must** point at the same URL. |
| `DEMO_ALICE_PASSWORD` | `approver` | Override the `alice` demo password. |
| `DEMO_OMAR_PASSWORD` | `operator` | Override the `omar` demo password. |
| `DEMO_ROOT_PASSWORD` | `admin` | Override the `root` demo password. |
| `DBOS_DEMO_SETTLE_DELAY` | `0.3` | Seconds the console waits after enqueuing/answering before rerunning, to let the worker settle. |

### Multi-host: use Postgres

The default SQLite database is per-host and fine for a single machine. To run
the worker and the app on **different hosts** (or to use more than one worker),
point both at a shared Postgres instead:

```bash
export DBOS_SYSTEM_DATABASE_URL="postgresql://user:pass@host:5432/dbos"

# terminal 1
python example/worker.py
# terminal 2 (same DBOS_SYSTEM_DATABASE_URL)
streamlit run example/app.py
```

## Tests

```bash
python example/smoke_test.py     # end-to-end: spawns the worker, drives it via DBOSClient
python example/test_auth.py      # fast, pure-logic auth/policy unit tests (no worker)
```
