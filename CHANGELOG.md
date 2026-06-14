# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0]

Initial release of **streamlit-dbos**, a bidirectional Streamlit custom
component for visualizing and driving DBOS durable workflows with
human-in-the-loop (HITL) support.

### Added

- **Workflow panel** (`dbos_workflow_panel`) — a theme-aware React/TypeScript
  component that renders a live list of DBOS workflows with status badges
  (Running / Enqueued / Success / Error / Cancelled) and expandable step
  timelines.
- **Human-in-the-loop action cards** for workflows blocked on input, in four
  flavors: `approval` (approve/reject), `choice` (one button per option),
  `text` (free-text response), and `form` (typed fields — text, number,
  textarea, select, checkbox).
- **Workflow management** — cancel, resume, and fork controls.
- **Client/worker architecture** — the Streamlit app acts as a `DBOSClient`
  against a separately running DBOS worker over a shared system database; the
  component never embeds or launches a DBOS runtime.
- **Optional authentication and authorization** (`streamlit_dbos.auth`) — a
  pluggable login (built-in `credentials` with sha256 `password_hash`, or
  Streamlit-native `oidc` via `st.login`) and a role-based `Policy` enforced in
  three layers: UI gating, server-side checks in `enqueue_workflow` /
  `dispatch_action`, and DBOS-native `@DBOS.required_roles` via identity
  stamping.
- **Helper functions** that bridge the component to DBOS:
  `serialize_workflow`, `list_workflow_dicts`, `hitl_request`,
  `enqueue_workflow`, and `dispatch_action`.
- **Example app** (`example/`) — a runnable worker plus a Streamlit operator
  console demonstrating the approval, choice, and form HITL patterns, with an
  optional three-role (operator / approver / admin) auth configuration.

[Unreleased]: https://github.com/neelneelpurk/streamlit-dbos/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/neelneelpurk/streamlit-dbos/releases/tag/v0.1.0
