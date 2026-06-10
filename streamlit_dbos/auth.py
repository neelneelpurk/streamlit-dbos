"""Native authentication & authorization for the streamlit-dbos component.

This module gives a Streamlit app two cooperating layers:

1. **Authentication** — identify the operator. Two pluggable backends:
   - ``"credentials"`` — a built-in username / password login form (passwords
     compared with :func:`hmac.compare_digest`; plaintext or sha256 hashes),
     for apps without an external identity provider.
   - ``"oidc"`` — Streamlit's native OpenID Connect login (``st.login`` /
     ``st.user`` / ``st.logout``), with roles read from a configurable claim.

2. **Authorization** — a role-based :class:`Policy` describing which roles may
   start each workflow, answer human-in-the-loop prompts, and manage workflows
   (cancel / resume / fork). The policy feeds both:
   - **DBOS-native RBAC**: the operator's identity & roles are attached at
     enqueue (``EnqueueOptions.authenticated_user`` / ``authenticated_roles``),
     so a workflow decorated with ``@DBOS.required_roles([...])`` is enforced by
     the worker at execution time.
   - **UI-side gating**: the panel hides controls the operator may not use, and
     :func:`streamlit_dbos.dispatch_action` refuses disallowed actions.

Everything here is optional — the component works fine without auth. Wire it up
only ``if someone wants to set up authentication and authorization``.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Identity & policy models
# ---------------------------------------------------------------------------
@dataclass
class User:
    """An authenticated operator."""

    username: str
    roles: List[str] = field(default_factory=list)
    display_name: Optional[str] = None
    email: Optional[str] = None

    @property
    def label(self) -> str:
        return self.display_name or self.username

    def has_any_role(self, roles: List[str]) -> bool:
        return any(r in self.roles for r in roles)


@dataclass
class Policy:
    """Role-based authorization policy.

    A role listed in ``admin_roles`` bypasses every check. ``"*"`` anywhere
    means "any authenticated user". ``start`` maps a workflow name (or ``"*"``)
    to the roles allowed to start it.
    """

    start: Dict[str, List[str]] = field(default_factory=lambda: {"*": ["*"]})
    respond: List[str] = field(default_factory=lambda: ["*"])
    manage: List[str] = field(default_factory=lambda: ["*"])
    admin_roles: List[str] = field(default_factory=list)

    # -- internals --
    def _allowed(self, user: Optional["User"], allowed_roles: List[str]) -> bool:
        if user is None:
            return False
        if self.admin_roles and user.has_any_role(self.admin_roles):
            return True
        if "*" in allowed_roles:
            return True
        return user.has_any_role(allowed_roles)

    # -- public checks --
    def can_start(self, user: Optional["User"], workflow_name: str) -> bool:
        allowed = self.start.get(workflow_name, self.start.get("*", []))
        return self._allowed(user, allowed)

    def can_respond(self, user: Optional["User"]) -> bool:
        return self._allowed(user, self.respond)

    def can_manage(self, user: Optional["User"]) -> bool:
        return self._allowed(user, self.manage)

    def can(self, user: Optional["User"], action: str) -> bool:
        """Check a panel action name: respond / cancel / resume / fork."""
        if action == "respond":
            return self.can_respond(user)
        if action in ("cancel", "resume", "fork"):
            return self.can_manage(user)
        if action == "refresh":
            return True
        return False


class AuthorizationError(Exception):
    """Raised when an operator attempts an action their roles don't permit."""


# ---------------------------------------------------------------------------
# Authentication config
# ---------------------------------------------------------------------------
@dataclass
class AuthConfig:
    """Authentication configuration.

    Parameters
    ----------
    backend:
        ``"credentials"`` (built-in login form) or ``"oidc"`` (Streamlit native
        OpenID Connect via ``st.login``).
    users:
        For ``"credentials"``: a mapping ``{username: {...}}`` where each entry
        has ``password`` (plaintext) or ``password_hash`` (sha256 hex), plus
        optional ``roles`` (list), ``name`` and ``email``.
    oidc_roles_claim:
        For ``"oidc"``: the ``st.user`` claim holding the operator's roles
        (a list, or a space/comma-separated string).
    oidc_username_claim:
        The ``st.user`` claim to use as the username (default ``"email"``).
    default_roles:
        Roles granted to every authenticated user (useful for OIDC when your
        IdP doesn't emit roles, or to give everyone a baseline role).
    title:
        Heading shown on the built-in login form.
    """

    backend: str = "credentials"
    users: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    oidc_roles_claim: str = "roles"
    oidc_username_claim: str = "email"
    default_roles: List[str] = field(default_factory=list)
    title: str = "Sign in"


# ---------------------------------------------------------------------------
# Credential verification (backend-agnostic, unit-testable)
# ---------------------------------------------------------------------------
def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify_credentials(
    config: AuthConfig, username: str, password: str
) -> Optional[User]:
    """Verify a username / password against ``config.users``.

    Returns a :class:`User` on success, or ``None``. Uses constant-time
    comparison and always hashes, so timing doesn't reveal whether the username
    exists.
    """
    record = config.users.get(username) or {}
    stored_hash = record.get("password_hash")
    if stored_hash is None and "password" in record:
        stored_hash = _sha256(record["password"])
    # Compare against a dummy hash when the user is unknown to avoid leaking
    # existence via timing.
    expected = stored_hash or _sha256("\x00 nonexistent \x00")
    ok = hmac.compare_digest(expected, _sha256(password)) and bool(record)
    if not ok:
        return None
    roles = list(record.get("roles", [])) + [
        r for r in config.default_roles if r not in record.get("roles", [])
    ]
    return User(
        username=username,
        roles=roles,
        display_name=record.get("name"),
        email=record.get("email"),
    )


def _roles_from_claim(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    if isinstance(value, str):
        return [p for p in value.replace(",", " ").split() if p]
    return [str(value)]


# ---------------------------------------------------------------------------
# Streamlit login gate
# ---------------------------------------------------------------------------
_SESSION_KEY = "_dbos_auth_user"


def current_user() -> Optional[User]:
    """Return the operator authenticated in this session, or ``None``.

    Safe to call without Streamlit installed (returns ``None``).
    """
    try:
        import streamlit as st
    except Exception:
        return None
    return st.session_state.get(_SESSION_KEY)


def logout() -> None:
    """Clear the current session's authentication."""
    import streamlit as st

    st.session_state.pop(_SESSION_KEY, None)
    user_obj = getattr(st, "user", None)
    if getattr(user_obj, "is_logged_in", False) and hasattr(st, "logout"):
        st.logout()


def login(config: AuthConfig) -> Optional[User]:
    """Authenticate the current Streamlit session.

    Renders the appropriate login UI and returns the :class:`User` once
    authenticated, otherwise ``None``. Typical usage near the top of an app::

        user = login(auth_config)
        if user is None:
            st.stop()

    The authenticated user is cached in ``st.session_state`` for the session.
    """
    import streamlit as st

    existing = st.session_state.get(_SESSION_KEY)
    if existing is not None:
        return existing

    if config.backend == "oidc":
        return _login_oidc(config)
    return _login_credentials(config)


def _login_oidc(config: AuthConfig) -> Optional[User]:
    import streamlit as st

    user_obj = getattr(st, "user", None)
    if not getattr(user_obj, "is_logged_in", False):
        st.subheader(config.title)
        st.write("Please sign in to continue.")
        st.button("Log in", type="primary", on_click=st.login)
        return None

    def _claim(name: str) -> Any:
        try:
            return user_obj.get(name)  # st.user supports mapping access
        except Exception:
            return getattr(user_obj, name, None)

    username = _claim(config.oidc_username_claim) or _claim("email") or "user"
    roles = _roles_from_claim(_claim(config.oidc_roles_claim))
    roles += [r for r in config.default_roles if r not in roles]
    user = User(
        username=str(username),
        roles=roles,
        display_name=_claim("name"),
        email=_claim("email"),
    )
    st.session_state[_SESSION_KEY] = user
    return user


def _login_credentials(config: AuthConfig) -> Optional[User]:
    import streamlit as st

    st.subheader(config.title)
    with st.form("dbos_login", clear_on_submit=False):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in", type="primary")
    if submitted:
        user = verify_credentials(config, username, password)
        if user is None:
            st.error("Invalid username or password.")
            return None
        st.session_state[_SESSION_KEY] = user
        st.rerun()
    return None
