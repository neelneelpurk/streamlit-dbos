# Security Policy

## Supported versions

`streamlit-dbos` is pre-1.0 and under active development. Security fixes are
applied to the latest released minor version; please upgrade to the most recent
release before reporting an issue.

| Version | Supported          |
| ------- | ------------------ |
| 0.1.x   | :white_check_mark: |
| < 0.1   | :x:                |

## Reporting a vulnerability

**Please do not report security vulnerabilities through public GitHub issues,
discussions, or pull requests.**

Instead, report them privately through either of these channels:

- **GitHub Security Advisories** — preferred. Open a private report via the
  repository's **Security → Report a vulnerability** tab
  (<https://github.com/neelneelpurk/streamlit-dbos/security/advisories/new>).
- **Email** — send details to `<security@example.com>` *(placeholder — replace
  with the maintainers' real security contact)*.

Please include:

- a description of the vulnerability and its impact,
- the affected version(s) and component (Python package, frontend, or the
  `example/`),
- step-by-step instructions to reproduce, and a proof of concept if you have one.

We will acknowledge your report, keep you informed of our progress, and credit
you in the release notes once a fix ships (unless you prefer to remain
anonymous). Please give us a reasonable window to release a fix before any
public disclosure.

## Security notes for this project

`streamlit-dbos` is an operator console that can **drive** durable workflows
(approve/reject decisions, cancel/resume/fork). Treat it as a privileged
control surface and configure it accordingly.

### Authentication backends

Authentication is **opt-in** and provided by `streamlit_dbos.auth`. Two backends
are available:

- **`credentials`** — a built-in username/password store. **Configure user
  records with `password_hash` (a sha256 hex digest), not plaintext
  `password`.** Credentials are compared with `hmac.compare_digest`, but a
  plaintext `password` value still leaves the secret sitting in your config.
  This backend is best for **internal, low-sensitivity** consoles; it is not a
  full identity provider (no MFA, lockout, rotation, or session revocation).
- **`oidc`** — Streamlit-native OpenID Connect (`st.login` / `st.user`).
  **Prefer this backend for production**, where you want a real identity
  provider, single sign-on, and centrally managed accounts.

### Authorization is enforced in three layers

Authorization (the role-based `Policy`) is enforced in **three** independent
layers — this is defense in depth. **Never rely on UI gating alone**; a tampered
or replaced frontend can send arbitrary actions, so the server-side and
DBOS-native layers are the ones that actually stop an under-privileged operator.

1. **UI gating** — `dbos_workflow_panel(..., user=user, policy=policy)` hides
   controls the operator's roles don't permit. Convenience only.
2. **Server-side policy checks** — `enqueue_workflow(...)` and
   `dispatch_action(..., user=user, policy=policy)` raise `AuthorizationError`
   before anything is sent to DBOS, so a tampered frontend cannot bypass them.
3. **DBOS-native RBAC** — `enqueue_workflow` stamps the operator's identity
   (`authenticated_user` / `authenticated_roles`) onto the workflow. The worker
   restores that context, so a workflow decorated with
   `@DBOS.required_roles([...])` is enforced **at execution time** — even if a
   workflow is enqueued out-of-band, the worker refuses to run its body for an
   under-privileged identity.

### Production deployment

- **Use Postgres + TLS for the shared system database.** The demo uses DBOS's
  SQLite system database, which is fine for a single host. For multi-host or
  production deployments, point `DBOS_SYSTEM_DATABASE_URL` at a Postgres
  instance reached over TLS so the worker and every Streamlit replica share one
  database without exposing credentials or workflow data in transit.
- **Serve the console over HTTPS** and restrict network access to trusted
  operators.
- **Keep dependencies current** (`streamlit`, `dbos`, and the frontend npm
  packages) so you pick up upstream security fixes.
