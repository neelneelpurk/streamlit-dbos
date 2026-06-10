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

import os
from typing import Any, Dict, List, Optional, Sequence, Union

import streamlit.components.v1 as components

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
    "dispatch_action",
    "hitl_request",
]


# ---------------------------------------------------------------------------
# Public component wrapper
# ---------------------------------------------------------------------------
def dbos_workflow_panel(
    workflows: Sequence[Dict[str, Any]],
    pending: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    title: str = "DBOS Workflows",
    show_completed: bool = True,
    allow_manage: bool = True,
    key: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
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
    key:
        A stable Streamlit key. Recommended so the component keeps its state
        (expanded rows, form inputs) across reruns.

    Returns
    -------
    Optional[dict]
        ``None`` until the operator interacts, then the most recent action
        dict. Every action carries a monotonically increasing ``nonce`` so you
        can dedupe repeated reruns. Shapes:

        - ``{"action": "respond", "nonce": int, "workflow_id": str,
          "topic": str, "response_type": str, "payload": Any}``
        - ``{"action": "cancel"|"resume"|"fork", "nonce": int,
          "workflow_id": str}``
        - ``{"action": "refresh", "nonce": int}``
    """
    return _component_func(
        workflows=list(workflows),
        pending=list(pending or []),
        title=title,
        show_completed=show_completed,
        allow_manage=allow_manage,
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
    title: Optional[str] = None,
    description: Optional[str] = None,
    options: Optional[List[str]] = None,
    fields: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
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
    req: Dict[str, Any] = {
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
def _jsonable(value: Any) -> Any:
    """Best-effort conversion of an arbitrary value into something JSON-safe."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return str(value)


def _serialize_step(step: Any) -> Dict[str, Any]:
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
    status: Any, steps: Optional[Sequence[Any]] = None
) -> Dict[str, Any]:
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
        "output": _jsonable(getattr(status, "output", None)),
        "error": str(err) if err else None,
        "steps": [_serialize_step(s) for s in (steps or [])],
    }


def list_workflow_dicts(
    client: Any,
    *,
    status: Optional[Union[str, List[str]]] = None,
    name: Optional[Union[str, List[str]]] = None,
    limit: int = 50,
    with_steps: bool = True,
    sort_desc: bool = True,
) -> List[Dict[str, Any]]:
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
    out: List[Dict[str, Any]] = []
    for s in statuses:
        steps = client.list_workflow_steps(s.workflow_id) if with_steps else []
        out.append(serialize_workflow(s, steps))
    return out


# ---------------------------------------------------------------------------
# Action dispatch (frontend action -> DBOS)
# ---------------------------------------------------------------------------
def dispatch_action(
    client: Any, action: Optional[Dict[str, Any]]
) -> Optional[str]:
    """Apply an action returned by :func:`dbos_workflow_panel` to DBOS.

    Returns a short human-readable message describing what happened, or
    ``None`` for no-ops (``None`` action or ``refresh``).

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

    Note: the same action value persists across reruns. Dedupe on the action's
    ``nonce`` before calling this so a single click isn't applied repeatedly.
    """
    if not action:
        return None

    kind = action.get("action")
    workflow_id = action.get("workflow_id")

    if kind == "refresh":
        return None
    if kind == "respond":
        client.send(workflow_id, action.get("payload"), action.get("topic"))
        return f"Sent response to workflow {workflow_id}"
    if kind == "cancel":
        client.cancel_workflow(workflow_id)
        return f"Cancelled workflow {workflow_id}"
    if kind == "resume":
        client.resume_workflow(workflow_id)
        return f"Resumed workflow {workflow_id}"
    if kind == "fork":
        handle = client.fork_workflow(workflow_id, 0)
        return f"Forked workflow {workflow_id} -> {handle.workflow_id}"
    return f"Unknown action: {kind}"
