# Contributing to streamlit-dbos

Thanks for your interest in improving **streamlit-dbos** — a bidirectional
[Streamlit](https://streamlit.io) custom component for visualizing and driving
[DBOS](https://dbos.dev) durable workflows with human-in-the-loop (HITL)
support. This guide covers how to set up a development environment, run the
tests, and submit changes.

By participating, you agree to abide by our
[Code of Conduct](CODE_OF_CONDUCT.md).

## Understand the architecture first

Before you run anything, it helps to know how the pieces fit together, because
**you almost always need to start the DBOS worker before the Streamlit app**.

The Streamlit app is a **client**, not a DBOS runtime. It connects to a
separately-running DBOS application (the **worker**) through DBOS's
[`DBOSClient`](https://docs.dbos.dev/python/reference/client) — both talk to the
same DBOS **system database**.

```
   ┌────────────────────────┐         ┌──────────────────────────────┐
   │  Streamlit app (app.py)│         │  DBOS worker (worker.py)     │
   │  DBOSClient            │  ┌────┐ │  DBOS() + DBOS.launch()      │
   │   • enqueue()          │◀▶│ DB │◀▶│   • drains the queue         │
   │   • list_workflows()   │  └────┘ │   • durably runs workflows   │
   │   • send() / get_event │  system │   • set_event() / recv()     │
   └────────────────────────┘   db    └──────────────────────────────┘
```

The worker owns workflow execution; the component package never imports or
launches a DBOS runtime. The worker's `DBOS.launch()` also creates and migrates
the system database — `DBOSClient` connects to it but does **not** run
migrations, so a fresh checkout will not work until the worker has started once.

## Project layout

| Path | What it is |
| --- | --- |
| `streamlit_dbos/__init__.py` | The Python component: `dbos_workflow_panel`, helper functions, the `_RELEASE` flag. |
| `streamlit_dbos/auth.py` | Optional authentication/authorization (`login`, `Policy`, `User`, `AuthConfig`, …). |
| `streamlit_dbos/frontend/` | The React + TypeScript frontend (Create React App). |
| `streamlit_dbos/frontend/build/` | Prebuilt frontend assets that ship in the package. |
| `example/` | A runnable demo: `worker.py`, `workflows.py`, `app.py`, `demo_auth.py`, plus tests. |

## Python development setup

### 1. Clone the repository

```bash
git clone https://github.com/neelneelpurk/streamlit-dbos.git
cd streamlit-dbos
```

### 2. Create a virtual environment

A virtual environment is **strongly recommended**. Besides the usual isolation
benefits, some systems ship a distribution-managed PyYAML that pip cannot
uninstall or upgrade; installing into a clean venv sidesteps that problem.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
```

### 3. Install the package with development extras

```bash
pip install -e ".[dev]"
```

This installs `streamlit-dbos` in editable mode along with the development
tooling (DBOS, `pytest`, `ruff`, and `pre-commit`).

### 4. Install the pre-commit hooks

```bash
pre-commit install
```

Now `ruff` runs automatically on every commit. To check or format everything by
hand:

```bash
ruff check .            # lint
ruff format .           # auto-format
pre-commit run --all-files
```

## Running the tests

```bash
pytest
```

Run only the integration suite, which spawns a **real DBOS worker process** and
drives it end to end through a `DBOSClient` (SQLite, no browser — enqueue →
observe → HITL handshake → dispatch → cancel, plus the auth layers):

```bash
pytest -m integration
```

Integration tests start an actual worker, so they are slower and require the
`dbos` dependency. The fast, pure-logic auth/policy tests run as part of the
default `pytest` invocation.

## Frontend development

The frontend is a React + TypeScript app under `streamlit_dbos/frontend`. You
only need a Node toolchain if you are changing the UI — the package ships with
the frontend prebuilt, so users never have to.

### 1. Install dependencies and start the dev server

```bash
cd streamlit_dbos/frontend
npm ci
npm start                # dev server on http://localhost:3001
```

### 2. Point the component at the dev server

Set `_RELEASE = False` in `streamlit_dbos/__init__.py`. With `_RELEASE` false,
the component loads the live dev server at `http://localhost:3001` instead of
the prebuilt assets, so your edits hot-reload in the running Streamlit app.

### 3. Build and ship

When you are done, rebuild the static assets and flip `_RELEASE` back to `True`:

```bash
npm run build            # emits streamlit_dbos/frontend/build
```

```python
# streamlit_dbos/__init__.py
_RELEASE = True          # serve the prebuilt assets again
```

**Always commit the rebuilt `frontend/build` output** when you change anything
under `frontend/src`, and make sure `_RELEASE` is back to `True` before you open
your pull request. The prebuilt bundle is what end users run.

## Pull request process

1. **Fork** the repository and create a topic branch from the default branch
   (e.g. `git checkout -b fix/workflow-badge-color`).
2. Make your change. Keep it focused — one logical change per pull request.
3. Make sure the relevant checks pass locally:
   - `ruff check .` and `ruff format .` (or `pre-commit run --all-files`)
   - `pytest` (and `pytest -m integration` if you touched the
     client/worker/dispatch logic)
   - `npm run build` with `_RELEASE = True` if you touched `frontend/src`
4. Update the docs (`README.md`, this file, or the `example/`) when behavior
   changes, and add an entry under `## [Unreleased]` in
   [`CHANGELOG.md`](CHANGELOG.md).
5. Open a pull request against the default branch. Fill in the
   [pull request template](.github/PULL_REQUEST_TEMPLATE.md): summarize the
   change, note the type of change, describe the testing you did, and complete
   the checklist.
6. A maintainer will review. Please respond to feedback and keep the branch up
   to date with the base branch.

## Commit style

- Write commit messages in the **imperative mood**: "Add HITL form validation",
  not "Added" or "Adds".
- Keep the summary line under ~72 characters; add a blank line and a body when
  the change needs explanation (the *why*, not just the *what*).
- Group related changes into a single commit; avoid mixing unrelated changes.

## Reporting bugs and requesting features

Use the issue templates under
[`.github/ISSUE_TEMPLATE`](.github/ISSUE_TEMPLATE) — there's a
[bug report](.github/ISSUE_TEMPLATE/bug_report.md) and a
[feature request](.github/ISSUE_TEMPLATE/feature_request.md) form. For security
issues, **do not open a public issue** — follow [SECURITY.md](SECURITY.md)
instead.

## License

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE) that covers the project.
