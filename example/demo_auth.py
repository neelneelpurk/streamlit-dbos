"""Demo authentication + authorization config for the streamlit-dbos example.

Shared by ``app.py`` (the operator console) and ``smoke_test.py``. In a real
app you'd load users from your secrets store or use the ``"oidc"`` backend with
your identity provider — these plaintext demo users are for illustration only.
"""

import os

import workflows as wf

from streamlit_dbos import AuthConfig, Policy

# Demo-only passwords. These are illustration credentials, NOT secrets — never
# ship plaintext passwords like this in production. They are read from env vars
# so deployments can override them, but the fallback defaults match the demo
# logins documented in example/README.md (alice/approver, omar/operator,
# root/admin).
_ALICE_PASSWORD = os.environ.get("DEMO_ALICE_PASSWORD", "approver")
_OMAR_PASSWORD = os.environ.get("DEMO_OMAR_PASSWORD", "operator")
_ROOT_PASSWORD = os.environ.get("DEMO_ROOT_PASSWORD", "admin")

# Three demo operators with different roles.
AUTH_CONFIG = AuthConfig(
    backend="credentials",
    title="Sign in to the DBOS console",
    users={
        "alice": {
            "password": _ALICE_PASSWORD,
            "name": "Alice (Approver)",
            "roles": [wf.ROLE_APPROVER, wf.ROLE_OPERATOR],
        },
        "omar": {
            "password": _OMAR_PASSWORD,
            "name": "Omar (Operator)",
            "roles": [wf.ROLE_OPERATOR],
        },
        "root": {
            "password": _ROOT_PASSWORD,
            "name": "Root (Admin)",
            "roles": [wf.ROLE_ADMIN],
        },
    },
)

# Authorization policy:
#   - operators and approvers can start the routing/onboarding workflows;
#   - only approvers/admins can start expense approvals (also enforced by DBOS
#     via @required_roles on the workflow itself);
#   - only approvers can answer human-in-the-loop prompts;
#   - only admins can cancel / resume / fork workflows.
POLICY = Policy(
    start={
        wf.WF_EXPENSE: [wf.ROLE_APPROVER],
        "*": [wf.ROLE_OPERATOR, wf.ROLE_APPROVER],
    },
    respond=[wf.ROLE_APPROVER],
    manage=[wf.ROLE_ADMIN],
    admin_roles=[wf.ROLE_ADMIN],
)

# To use OpenID Connect instead (Streamlit native st.login), configure
# .streamlit/secrets.toml per the Streamlit auth docs and swap AUTH_CONFIG for:
#
#   AUTH_CONFIG = AuthConfig(
#       backend="oidc",
#       oidc_roles_claim="roles",        # the claim your IdP puts roles in
#       oidc_username_claim="email",
#       default_roles=[wf.ROLE_OPERATOR],
#   )
