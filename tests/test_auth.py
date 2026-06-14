"""Fast, pure-logic unit tests for the auth/authz layer (no DBOS / worker)."""

import hashlib

from streamlit_dbos import AuthConfig, Policy, User, verify_credentials
from streamlit_dbos.auth import _roles_from_claim


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------
def test_policy_matrix():
    p = Policy(
        start={"expense": ["approver"], "*": ["operator", "approver"]},
        respond=["approver"],
        manage=["admin"],
        admin_roles=["admin"],
    )
    approver = User("a", ["approver", "operator"])
    operator = User("o", ["operator"])
    admin = User("r", ["admin"])

    # start: per-workflow override + wildcard fallback
    assert p.can_start(approver, "expense")
    assert not p.can_start(operator, "expense")
    assert p.can_start(operator, "routing")  # falls back to "*"
    assert p.can_start(admin, "expense")  # admin bypasses

    # respond
    assert p.can_respond(approver)
    assert not p.can_respond(operator)
    assert p.can_respond(admin)  # admin bypass

    # manage
    assert p.can_manage(admin)
    assert not p.can_manage(approver)

    # action dispatcher mapping
    assert p.can(admin, "cancel") and p.can(admin, "resume") and p.can(admin, "fork")
    assert not p.can(operator, "cancel")
    assert p.can(approver, "respond")
    assert p.can(operator, "refresh")  # refresh is always allowed

    # anonymous (None user) is denied everything but refresh
    assert not p.can_start(None, "routing")
    assert not p.can(None, "cancel")
    assert p.can(None, "refresh")

    # an unknown action name is denied
    assert not p.can(admin, "frobnicate")


def test_wildcard_open_policy():
    p = Policy()  # defaults: everyone can do everything
    u = User("x", [])
    assert p.can_start(u, "anything")
    assert p.can_respond(u) and p.can_manage(u)
    # but still requires an authenticated user
    assert not p.can_start(None, "anything")
    assert not p.can_respond(None) and not p.can_manage(None)


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------
def test_user_has_any_role_and_label():
    u = User("jdoe", ["operator", "viewer"])
    assert u.has_any_role(["operator"])
    assert u.has_any_role(["admin", "viewer"])
    assert not u.has_any_role(["admin"])
    assert not u.has_any_role([])
    # label falls back to username when no display_name is set
    assert u.label == "jdoe"

    named = User("jdoe", [], display_name="Jane Doe")
    assert named.label == "Jane Doe"


# ---------------------------------------------------------------------------
# verify_credentials
# ---------------------------------------------------------------------------
def test_verify_credentials_plaintext_and_hash():
    sha = hashlib.sha256(b"s3cret").hexdigest()
    cfg = AuthConfig(
        backend="credentials",
        users={
            "plain": {
                "password": "pw",
                "roles": ["operator"],
                "name": "Plain",
                "email": "plain@corp.com",
            },
            "hashed": {"password_hash": sha, "roles": ["approver"]},
        },
        default_roles=["viewer"],
    )
    # plaintext
    u = verify_credentials(cfg, "plain", "pw")
    assert u is not None and u.display_name == "Plain"
    assert u.email == "plain@corp.com"
    assert "operator" in u.roles and "viewer" in u.roles  # default role merged
    assert verify_credentials(cfg, "plain", "nope") is None

    # hashed
    h = verify_credentials(cfg, "hashed", "s3cret")
    assert h is not None and "approver" in h.roles
    # default role still merged for the hashed user
    assert "viewer" in h.roles
    # the hashed user has no name/email configured
    assert h.display_name is None and h.email is None
    assert verify_credentials(cfg, "hashed", "wrong") is None

    # unknown user
    assert verify_credentials(cfg, "ghost", "x") is None


def test_verify_credentials_default_roles_not_duplicated():
    cfg = AuthConfig(
        users={"u": {"password": "pw", "roles": ["viewer"]}},
        default_roles=["viewer", "operator"],
    )
    u = verify_credentials(cfg, "u", "pw")
    assert u is not None
    # "viewer" was already on the user; it must not be duplicated by the merge.
    assert u.roles.count("viewer") == 1
    assert "operator" in u.roles


# ---------------------------------------------------------------------------
# _roles_from_claim
# ---------------------------------------------------------------------------
def test_roles_from_claim():
    # list / tuple -> stringified entries, order preserved
    assert _roles_from_claim(["a", "b"]) == ["a", "b"]
    assert _roles_from_claim(("a", "b")) == ["a", "b"]
    assert _roles_from_claim([1, 2]) == ["1", "2"]

    # comma- and/or space-separated string
    assert _roles_from_claim("a,b") == ["a", "b"]
    assert _roles_from_claim("a b") == ["a", "b"]
    assert _roles_from_claim("a, b   c") == ["a", "b", "c"]
    assert _roles_from_claim("") == []

    # scalar (non-string, non-sequence) -> single stringified role
    assert _roles_from_claim(7) == ["7"]

    # None -> empty
    assert _roles_from_claim(None) == []
