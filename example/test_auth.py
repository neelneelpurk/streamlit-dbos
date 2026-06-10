"""Fast, pure-logic unit tests for the auth/authz layer (no DBOS / worker).

Run::

    python example/test_auth.py
"""

import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from streamlit_dbos import AuthConfig, Policy, User, verify_credentials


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
    print("[ok] policy matrix")


def test_wildcard_open_policy():
    p = Policy()  # defaults: everyone can do everything
    u = User("x", [])
    assert p.can_start(u, "anything")
    assert p.can_respond(u) and p.can_manage(u)
    # but still requires an authenticated user
    assert not p.can_start(None, "anything")
    print("[ok] default open policy")


def test_verify_credentials_plaintext_and_hash():
    sha = hashlib.sha256(b"s3cret").hexdigest()
    cfg = AuthConfig(
        backend="credentials",
        users={
            "plain": {"password": "pw", "roles": ["operator"], "name": "Plain"},
            "hashed": {"password_hash": sha, "roles": ["approver"]},
        },
        default_roles=["viewer"],
    )
    # plaintext
    u = verify_credentials(cfg, "plain", "pw")
    assert u is not None and u.display_name == "Plain"
    assert "operator" in u.roles and "viewer" in u.roles  # default role merged
    assert verify_credentials(cfg, "plain", "nope") is None
    # hashed
    h = verify_credentials(cfg, "hashed", "s3cret")
    assert h is not None and "approver" in h.roles
    assert verify_credentials(cfg, "hashed", "wrong") is None
    # unknown user
    assert verify_credentials(cfg, "ghost", "x") is None
    print("[ok] verify_credentials (plaintext + sha256)")


if __name__ == "__main__":
    test_policy_matrix()
    test_wildcard_open_policy()
    test_verify_credentials_plaintext_and_hash()
    print("\nAUTH UNIT TESTS PASSED ✅")
