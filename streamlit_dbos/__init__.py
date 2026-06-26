"""streamlit-dbos — a bidirectional Streamlit custom component for visualizing
and driving DBOS durable workflows, with first-class human-in-the-loop (HITL)
support.

The component renders a panel of DBOS workflows (status badges + step
timelines), surfaces any workflows that are blocking on human input, and sends
the operator's decisions back to Python. Helper functions in this module bridge
the component to the DBOS runtime: they serialize ``WorkflowStatus`` /
``StepInfo`` objects into the JSON the frontend expects, and dispatch the
actions the frontend returns (respond / cancel / resume / fork) onto DBOS.
"""

import logging
import os
import uuid
from collections.abc import Sequence
from typing import Any

import streamlit.components.v1 as components

from .auth import (
    AuthConfig,
    AuthorizationError,
    Policy,
    User,
    current_user,
    login,
    logout,
    verify_credentials,
)

# ---------------------------------------------------------------------------
# Module logger
#
# Library style: we attach a named logger but never configure handlers or call
# ``logging.basicConfig`` — that is the responsibility of the host application.
# Without configuration these records are simply discarded (or surfaced by the
# host's logging setup, e.g. Streamlit's), so importing this package stays a
# silent, side-effect-free operation.
# ---------------------------------------------------------------------------
logger = logging.getLogger("streamlit_dbos")

# ---------------------------------------------------------------------------
# Component declaration
#
# Flip ``_RELEASE`` to False to develop the frontend against a live dev server
# (``npm start`` in ``streamlit_dbos/frontend``). When True (the default for a
# distributed package) the prebuilt assets in ``frontend/build`` are served.
# ---------------------------------------------------------------------------
_RELEASE = True

if not _RELEASE:
    _component_func = components.declare_component(
        "dbos_workflow_panel",
        url="http://localhost:3001",
    )
else:
    _parent_dir = os.path.dirname(os.path.abspath(__file__))
    _build_dir = os.path.join(_parent_dir, "frontend", "build")
    _component_func = components.declare_component(
        "dbos_workflow_panel", path=_build_dir
    )

__all__ = [
    "dbos_workflow_panel",
    "serialize_workflow",
    "list_workflow_dicts",
    "enqueue_workflow",
    "dispatch_action",
    "hitl_request",
    # auth / authz
    "AuthConfig",
    "Policy",
    "User",
    "AuthorizationError",
    "login",
    "logout",
    "current_user",
    "verify_credentials",
]


# ---------------------------------------------------------------------------
# Public component wrapper
# ---------------------------------------------------------------------------
def dbos_workflow_panel(
    workflows: Sequence[dict[str, Any]],
    pending: Sequence[dict[str, Any]] | None = None,
    *,
    title: str = "DBOS Workflows",
    show_completed: bool = True,
    allow_manage: bool = True,
    allow_respond: bool = True,
    user: User | None = None,
    policy: Policy | None = None,
    key: str | None = None,
) -> dict[str, Any] | None:
    """Render the DBOS workflow panel.

    Parameters
    ----------
    workflows:
        A list of workflow dicts as produced by :func:`serialize_workflow` /
        :func:`list_workflow_dicts`. Each has at least ``id``, ``name`` and
        ``status``; optionally ``created_at``, ``updated_at``, ``queue_name``,
        ``output``, ``error`` and a ``steps`` list.
    pending:
        A list of human-in-the-loop request dicts (see :func:`hitl_request`)
        describing workflows that are blocked waiting for operator input.
    title:
        Heading shown above the panel.
    show_completed:
        When False, only active (PENDING / ENQUEUED / DELAYED) workflows are
        listed.
    allow_manage:
        When False, the cancel / resume / fork management buttons are hidden.
    allow_respond:
        When False, HITL action controls are shown read-only (no submit).
    user:
        The authenticated :class:`~streamlit_dbos.auth.User`, if any. When
        provided, their name/roles are shown in the panel header.
    policy:
        An optional :class:`~streamlit_dbos.auth.Policy`. When given together
        with ``user``, it overrides ``allow_manage`` / ``allow_respond`` from
        the user's roles (UI gating). Server-side enforcement still happens in
        :func:`dispatch_action`.
    key:
        A stable Streamlit key. Recommended so the component keeps its state
        (expanded rows, form inputs) across reruns.

    Returns
    -------
    dict | None
        ``None`` until the operator interacts, then the most recent action
        dict. Every action carries a monotonically increasing ``nonce`` so you
        can dedupe repeated reruns. Shapes:

        - ``{"action": "respond", "nonce": int, "workflow_id": str,
          "topic": str, "response_type": str, "payload": Any}``
        - ``{"action": "cancel"|"resume"|"fork", "nonce": int,
          "workflow_id": str}``
        - ``{"action": "refresh", "nonce": int}``
    """
    # If a policy + user are supplied, derive UI permissions from the roles.
    if policy is not None:
        allow_manage = allow_manage and policy.can_manage(user)
        allow_respond = allow_respond and policy.can_respond(user)

    return _component_func(
        workflows=list(workflows),
        pending=list(pending or []),
        title=title,
        show_completed=show_completed,
        allow_manage=allow_manage,
        allow_respond=allow_respond,
        current_user=user.label if user is not None else None,
        current_roles=list(user.roles) if user is not None else None,
        key=key,
        default=None,
    )


# ---------------------------------------------------------------------------
# HITL request builder
# ---------------------------------------------------------------------------
def hitl_request(
    workflow_id: str,
    topic: str,
    *,
    type: str = "approval",
    title: str | None = None,
    description: str | None = None,
    options: list[str] | None = None,
    fields: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a human-in-the-loop request dict for ``pending=``.

    ``type`` is one of:

    - ``"approval"`` — renders Approve / Reject buttons. Response payload:
      ``{"approved": bool}``.
    - ``"choice"`` — one button per entry in ``options``. Payload:
      ``{"choice": str}``.
    - ``"text"`` — a free-text box. Payload: ``{"text": str}``.
    - ``"form"`` — a set of ``fields`` submitted together. Payload: a dict
      keyed by each field's ``name``. Each field is
      ``{"name", "label"?, "type"?, "options"?, "default"?}`` where ``type``
      is one of ``text|number|textarea|select|checkbox``.

    ``topic`` is the DBOS topic the workflow is ``recv``-ing on; the operator's
    payload is delivered there by :func:`dispatch_action`.
    """
    req: dict[str, Any] = {
        "workflow_id": workflow_id,
        "topic": topic,
        "type": type,
    }
    if title is not None:
        req["title"] = title
    if description is not None:
        req["description"] = description
    if options is not None:
        req["options"] = options
    if fields is not None:
        req["fields"] = fields
    return req


# ---------------------------------------------------------------------------
# Serialization helpers (DBOS -> JSON for the frontend)
# ---------------------------------------------------------------------------
# Upper bound on how deeply :func:`_jsonable` will recurse before substituting a
# placeholder. Workflow outputs are normally shallow; this is a safety net so a
# pathologically nested (or maliciously crafted) value can never exhaust the
# Python recursion limit while being serialized for the frontend.
_JSONABLE_MAX_DEPTH = 200

# Placeholders substituted in place of values that can't be safely serialized.
_JSONABLE_CIRCULAR = "<circular>"
_JSONABLE_TOO_DEEP = "<max-depth-exceeded>"


def _jsonable(value: Any) -> Any:
    """Best-effort conversion of an arbitrary value into something JSON-safe.

    Recursion into dicts/lists/tuples is bounded so the function can never
    infinite-loop on a self-referential container or hit Python's recursion
    limit on a pathologically deep one:

    - A container already being serialized higher up the call stack (a cycle)
      is replaced with the string ``"<circular>"``.
    - Nesting deeper than :data:`_JSONABLE_MAX_DEPTH` levels is replaced with
      the string ``"<max-depth-exceeded>"``.

    These guards only ever trip on genuinely cyclic or extraordinarily deep
    input; ordinary scalars, dicts, lists and tuples serialize exactly as
    before. Non-JSON scalars (and any container that exceeds the guards) fall
    back to ``str(value)``.
    """

    def _convert(val: Any, depth: int, seen: frozenset[int]) -> Any:
        if val is None or isinstance(val, (bool, int, float, str)):
            return val
        if isinstance(val, (dict, list, tuple)):
            # Cycle detection by container identity (ids of the ancestor
            # containers currently on the recursion stack).
            if id(val) in seen:
                return _JSONABLE_CIRCULAR
            if depth >= _JSONABLE_MAX_DEPTH:
                return _JSONABLE_TOO_DEEP
            child_seen = seen | {id(val)}
            if isinstance(val, dict):
                return {
                    str(k): _convert(v, depth + 1, child_seen) for k, v in val.items()
                }
            return [_convert(v, depth + 1, child_seen) for v in val]
        return str(val)

    return _convert(value, 0, frozenset())


def _serialize_step(step: Any) -> dict[str, Any]:
    """Serialize a DBOS ``StepInfo`` (a TypedDict / mapping) into JSON."""
    get = step.get if hasattr(step, "get") else (lambda k, d=None: getattr(step, k, d))
    err = get("error")
    return {
        "function_id": get("function_id"),
        "function_name": get("function_name"),
        "output": _jsonable(get("output")),
        "error": str(err) if err else None,
        "child_workflow_id": get("child_workflow_id"),
        "started_at": get("started_at_epoch_ms"),
        "completed_at": get("completed_at_epoch_ms"),
    }


def serialize_workflow(
    status: Any, steps: Sequence[Any] | None = None
) -> dict[str, Any]:
    """Serialize a DBOS ``WorkflowStatus`` (+ optional ``StepInfo`` list) into
    the dict shape consumed by :func:`dbos_workflow_panel`."""
    err = getattr(status, "error", None)
    return {
        "id": status.workflow_id,
        "name": getattr(status, "name", "") or "",
        "status": getattr(status, "status", "") or "",
        "created_at": getattr(status, "created_at", None),
        "updated_at": getattr(status, "updated_at", None),
        "queue_name": getattr(status, "queue_name", None),
        "authenticated_user": getattr(status, "authenticated_user", None),
        "output": _jsonable(getattr(status, "output", None)),
        "error": str(err) if err else None,
        "steps": [_serialize_step(s) for s in (steps or [])],
    }


def list_workflow_dicts(
    client: Any,
    *,
    status: str | list[str] | None = None,
    name: str | list[str] | None = None,
    limit: int = 50,
    with_steps: bool = True,
    sort_desc: bool = True,
) -> list[dict[str, Any]]:
    """Query DBOS and return workflows already serialized for the panel.

    Thin convenience wrapper over ``client.list_workflows`` +
    ``client.list_workflow_steps``.

    Parameters
    ----------
    client:
        A ``dbos.DBOSClient`` (recommended for a Streamlit app, which observes a
        separately-running DBOS application via its system database). The static
        ``dbos.DBOS`` class also works, since it exposes the same methods.
    """
    statuses = client.list_workflows(
        status=status, name=name, limit=limit, sort_desc=sort_desc
    )
    out: list[dict[str, Any]] = []
    for s in statuses:
        steps: list[Any] = []
        if with_steps:
            # One workflow whose steps can't be fetched (e.g. a transient
            # system-DB hiccup, or a workflow that vanished mid-listing) must not
            # break the whole panel: degrade to an empty step list for it.
            try:
                steps = client.list_workflow_steps(s.workflow_id)
            except Exception:  # noqa: BLE001 — defensive: never fail the listing
                logger.warning(
                    "Failed to list steps for workflow %s; falling back to no steps.",
                    getattr(s, "workflow_id", "<unknown>"),
                    exc_info=True,
                )
                steps = []
        out.append(serialize_workflow(s, steps))
    return out


# ---------------------------------------------------------------------------
# Enqueue with identity (frontend "start" -> DBOS, with DBOS-native RBAC)
# ---------------------------------------------------------------------------
def enqueue_workflow(
    client: Any,
    queue_name: str,
    workflow_name: str,
    *args: Any,
    user: User | None = None,
    policy: Policy | None = None,
    workflow_id: str | None = None,
    **enqueue_options: Any,
) -> str:
    """Enqueue a workflow by name, attaching the operator's identity.

    The operator's ``username`` and ``roles`` are written onto the workflow as
    ``authenticated_user`` / ``authenticated_roles``. The DBOS worker restores
    that auth context when it runs the workflow, so any workflow decorated with
    ``@DBOS.required_roles([...])`` is enforced natively at execution time.

    If a ``policy`` is supplied it is checked first; an :class:`AuthorizationError`
    is raised when ``user`` may not start ``workflow_name``.

    ``queue_name`` and ``workflow_name`` must each be a non-empty string; a
    :class:`ValueError` is raised otherwise (clearly-invalid input would
    otherwise be forwarded to the client and fail more obscurely downstream).

    Returns the new workflow's id.
    """
    if not isinstance(queue_name, str) or not queue_name:
        raise ValueError("queue_name must be a non-empty string.")
    if not isinstance(workflow_name, str) or not workflow_name:
        raise ValueError("workflow_name must be a non-empty string.")

    if policy is not None and not policy.can_start(user, workflow_name):
        who = user.label if user is not None else "anonymous"
        raise AuthorizationError(f"{who} is not permitted to start '{workflow_name}'.")

    options: dict[str, Any] = {
        "queue_name": queue_name,
        "workflow_name": workflow_name,
        "workflow_id": workflow_id or str(uuid.uuid4()),
    }
    if user is not None:
        options["authenticated_user"] = user.username
        options["authenticated_roles"] = list(user.roles)
    options.update(enqueue_options)

    handle = client.enqueue(options, *args)
    logger.info(
        "Enqueued workflow %s (%s) on queue %s as %s",
        options["workflow_id"],
        workflow_name,
        queue_name,
        user.label if user is not None else "anonymous",
    )
    return handle.workflow_id


# ---------------------------------------------------------------------------
# Action dispatch (frontend action -> DBOS)
# ---------------------------------------------------------------------------
def dispatch_action(
    client: Any,
    action: dict[str, Any] | None,
    *,
    user: User | None = None,
    policy: Policy | None = None,
) -> str | None:
    """Apply an action returned by :func:`dbos_workflow_panel` to DBOS.

    Returns a short human-readable message describing what happened, or
    ``None`` for no-ops (``None`` action or ``refresh``).

    A ``respond`` / ``cancel`` / ``resume`` / ``fork`` action whose
    ``workflow_id`` is missing or falsy is ignored (the client is never called
    with ``None``); the returned message is ``f"Ignored {kind}: missing
    workflow_id"``.

    For ``respond`` actions, the operator's ``payload`` is delivered to the
    waiting workflow with ``client.send(workflow_id, payload, topic)`` — the
    workflow (running in the DBOS worker process) receives it from its
    ``DBOS.recv(topic)`` call and decides how to interpret it.

    Parameters
    ----------
    client:
        A ``dbos.DBOSClient`` (or the static ``dbos.DBOS`` class — both expose
        ``send`` / ``cancel_workflow`` / ``resume_workflow`` / ``fork_workflow``).
    action:
        The action dict returned by :func:`dbos_workflow_panel`.
    user, policy:
        When both are supplied, the action is authorized against the policy
        before being applied; an :class:`AuthorizationError` is raised if the
        operator's roles don't permit it. For ``respond`` actions the operator's
        identity is stamped onto the payload (``_actor`` / ``_roles``) so the
        workflow has an audit trail of who responded.

    Note: the same action value persists across reruns. Dedupe on the action's
    ``nonce`` before calling this so a single click isn't applied repeatedly.
    """
    if not action:
        return None

    # `action` is dict[str, Any], so these values are genuinely Any; annotate as
    # such so mypy doesn't widen them to `Any | None` (from dict.get's overload)
    # and reject passing `kind` to the str-typed Policy.can / client calls.
    kind: Any = action.get("action")
    workflow_id: Any = action.get("workflow_id")

    if policy is not None and not policy.can(user, kind):
        who = user.label if user is not None else "anonymous"
        raise AuthorizationError(f"{who} is not permitted to '{kind}'.")

    if kind == "refresh":
        return None

    # The four workflow-targeting actions require a workflow id. Guard against a
    # malformed action (e.g. a stale/partial dict from the frontend) so we never
    # hand ``None`` to the client and trigger an opaque failure.
    if kind in ("respond", "cancel", "resume", "fork") and not workflow_id:
        msg = f"Ignored {kind}: missing workflow_id"
        logger.warning(msg)
        return msg

    if kind == "respond":
        payload = action.get("payload")
        if user is not None and isinstance(payload, dict):
            payload = {**payload, "_actor": user.username, "_roles": list(user.roles)}
        client.send(workflow_id, payload, action.get("topic"))
        actor = f" by {user.label}" if user is not None else ""
        logger.info("Sent response to workflow %s%s", workflow_id, actor)
        return f"Sent response to workflow {workflow_id}{actor}"
    if kind == "cancel":
        client.cancel_workflow(workflow_id)
        logger.info("Cancelled workflow %s", workflow_id)
        return f"Cancelled workflow {workflow_id}"
    if kind == "resume":
        client.resume_workflow(workflow_id)
        logger.info("Resumed workflow %s", workflow_id)
        return f"Resumed workflow {workflow_id}"
    if kind == "fork":
        handle = client.fork_workflow(workflow_id, 0)
        logger.info("Forked workflow %s -> %s", workflow_id, handle.workflow_id)
        return f"Forked workflow {workflow_id} -> {handle.workflow_id}"
    return f"Unknown action: {kind}"
