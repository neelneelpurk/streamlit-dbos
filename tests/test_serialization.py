"""Unit tests for the DBOS -> JSON serialization helpers (no DBOS / worker)."""

import types

from streamlit_dbos import (
    hitl_request,
    list_workflow_dicts,
    serialize_workflow,
)
from streamlit_dbos import _jsonable, _serialize_step

from tests.conftest import FakeClient


# ---------------------------------------------------------------------------
# _jsonable
# ---------------------------------------------------------------------------
def test_jsonable_scalars():
    assert _jsonable(None) is None
    assert _jsonable(True) is True
    assert _jsonable(1) == 1
    assert _jsonable(1.5) == 1.5
    assert _jsonable("hi") == "hi"


def test_jsonable_nested_dict_and_list():
    out = _jsonable({"a": [1, {"b": 2}], "c": "x"})
    assert out == {"a": [1, {"b": 2}], "c": "x"}
    # non-string dict keys are coerced to strings
    assert _jsonable({1: "v"}) == {"1": "v"}


def test_jsonable_tuple_becomes_list():
    out = _jsonable((1, 2, 3))
    assert out == [1, 2, 3]
    assert isinstance(out, list)


def test_jsonable_non_json_object_stringified():
    class Thing:
        def __str__(self):
            return "THING"

    assert _jsonable(Thing()) == "THING"
    # nested inside a container too
    assert _jsonable({"k": Thing()}) == {"k": "THING"}


# ---------------------------------------------------------------------------
# _serialize_step
# ---------------------------------------------------------------------------
def test_serialize_step_dict_like():
    step = {
        "function_id": 3,
        "function_name": "validate",
        "output": {"ok": True},
        "error": None,
        "child_workflow_id": None,
        "started_at_epoch_ms": 100,
        "completed_at_epoch_ms": 200,
    }
    out = _serialize_step(step)
    assert out == {
        "function_id": 3,
        "function_name": "validate",
        "output": {"ok": True},
        "error": None,
        "child_workflow_id": None,
        "started_at": 100,
        "completed_at": 200,
    }


def test_serialize_step_attribute_like():
    step = types.SimpleNamespace(
        function_id=1,
        function_name="payout",
        output="done",
        error=None,
        child_workflow_id="child-1",
        started_at_epoch_ms=10,
        completed_at_epoch_ms=20,
    )
    out = _serialize_step(step)
    assert out["function_id"] == 1
    assert out["function_name"] == "payout"
    assert out["output"] == "done"
    assert out["child_workflow_id"] == "child-1"
    assert out["started_at"] == 10
    assert out["completed_at"] == 20


def test_serialize_step_error_stringified():
    step = {"function_name": "boom", "error": ValueError("kaboom")}
    out = _serialize_step(step)
    assert out["error"] == "kaboom"
    assert isinstance(out["error"], str)


# ---------------------------------------------------------------------------
# serialize_workflow
# ---------------------------------------------------------------------------
class _Status:
    """A minimal stub of a DBOS ``WorkflowStatus``."""

    def __init__(self, **kwargs):
        self.workflow_id = kwargs.get("workflow_id", "wf-1")
        self.name = kwargs.get("name", "expense_approval")
        self.status = kwargs.get("status", "PENDING")
        self.created_at = kwargs.get("created_at", 1000)
        self.updated_at = kwargs.get("updated_at", 2000)
        self.queue_name = kwargs.get("queue_name", "hitl_queue")
        self.authenticated_user = kwargs.get("authenticated_user", "alice")
        self.output = kwargs.get("output", None)
        self.error = kwargs.get("error", None)


def test_serialize_workflow_basic():
    status = _Status(output={"result": "APPROVED"})
    steps = [{"function_name": "validate", "function_id": 1}]
    out = serialize_workflow(status, steps)
    assert out["id"] == "wf-1"
    assert out["name"] == "expense_approval"
    assert out["status"] == "PENDING"
    assert out["created_at"] == 1000
    assert out["updated_at"] == 2000
    assert out["queue_name"] == "hitl_queue"
    assert out["authenticated_user"] == "alice"
    assert out["output"] == {"result": "APPROVED"}
    assert out["error"] is None
    assert len(out["steps"]) == 1
    assert out["steps"][0]["function_name"] == "validate"


def test_serialize_workflow_error_stringified_and_no_steps():
    status = _Status(status="ERROR", error=RuntimeError("nope"))
    out = serialize_workflow(status)
    assert out["status"] == "ERROR"
    assert out["error"] == "nope"
    assert out["steps"] == []


# ---------------------------------------------------------------------------
# hitl_request
# ---------------------------------------------------------------------------
def test_hitl_request_minimal():
    req = hitl_request("wf-1", "decision")
    assert req == {"workflow_id": "wf-1", "topic": "decision", "type": "approval"}
    # optional fields are omitted entirely when not provided
    for key in ("title", "description", "options", "fields"):
        assert key not in req


def test_hitl_request_each_type_with_options():
    approval = hitl_request("w", "t", type="approval", title="Approve?")
    assert approval["type"] == "approval" and approval["title"] == "Approve?"

    choice = hitl_request(
        "w", "t", type="choice", description="pick", options=["A", "B"]
    )
    assert choice["type"] == "choice"
    assert choice["description"] == "pick"
    assert choice["options"] == ["A", "B"]
    assert "fields" not in choice

    text = hitl_request("w", "t", type="text", title="Notes")
    assert text["type"] == "text" and text["title"] == "Notes"

    fields = [{"name": "team", "type": "select", "options": ["X"]}]
    form = hitl_request("w", "t", type="form", fields=fields)
    assert form["type"] == "form"
    assert form["fields"] == fields
    assert "options" not in form


# ---------------------------------------------------------------------------
# list_workflow_dicts (against a FakeClient, no DBOS)
# ---------------------------------------------------------------------------
def test_list_workflow_dicts_with_steps():
    client = FakeClient(
        statuses=[_Status(workflow_id="a"), _Status(workflow_id="b")],
        steps={
            "a": [{"function_name": "validate", "function_id": 1}],
            "b": [],
        },
    )
    dicts = list_workflow_dicts(client, status="PENDING", name="expense_approval",
                                limit=10)
    assert [d["id"] for d in dicts] == ["a", "b"]
    assert dicts[0]["steps"][0]["function_name"] == "validate"
    assert dicts[1]["steps"] == []

    # the query filters were forwarded to the client
    call = client.list_workflows_calls[0]
    assert call == {
        "status": "PENDING",
        "name": "expense_approval",
        "limit": 10,
        "sort_desc": True,
    }
    # steps were fetched per workflow
    assert client.list_steps_calls == ["a", "b"]


def test_list_workflow_dicts_without_steps():
    client = FakeClient(
        statuses=[_Status(workflow_id="a")],
        steps={"a": [{"function_name": "validate"}]},
    )
    dicts = list_workflow_dicts(client, with_steps=False)
    assert dicts[0]["steps"] == []
    # no per-workflow step query when with_steps=False
    assert client.list_steps_calls == []
