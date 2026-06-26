"""Shared pytest fixtures for the streamlit-dbos test suite.

Inserts the repo root and the ``example/`` directory onto ``sys.path`` so the
unit tests can ``import streamlit_dbos`` (the package under test) as well as the
demo modules (``import workflows`` / ``import demo_auth``) without installing
anything. Also provides a DBOS-free :class:`FakeClient` stub that records the
calls the panel helpers make, so the dispatch / enqueue / listing logic can be
tested without a running DBOS worker.
"""

import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(_HERE)
_EXAMPLE_DIR = os.path.join(_REPO_ROOT, "example")

# Repo root first (so ``import streamlit_dbos`` resolves the package), then the
# example dir (so ``import workflows`` / ``import demo_auth`` resolve).
for _path in (_REPO_ROOT, _EXAMPLE_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)


class _Handle:
    """Minimal stand-in for a DBOS workflow handle (has ``workflow_id``)."""

    def __init__(self, workflow_id):
        self.workflow_id = workflow_id


class FakeClient:
    """A DBOS-free stub of ``dbos.DBOSClient`` for the no-worker unit tests.

    Records every ``send`` / ``cancel_workflow`` / ``resume_workflow`` /
    ``fork_workflow`` / ``enqueue`` call onto attributes so tests can assert on
    them, and returns canned ``list_workflows`` / ``list_workflow_steps``
    results (configurable per instance).
    """

    def __init__(self, statuses=None, steps=None):
        # Canned query results.
        self.statuses = list(statuses or [])
        self.steps = dict(steps or {})
        # Recorded calls.
        self.sent = []  # list of (workflow_id, payload, topic)
        self.cancelled = []  # list of workflow_id
        self.resumed = []  # list of workflow_id
        self.forked = []  # list of (workflow_id, start_step)
        self.enqueued = []  # list of (options_dict, args_tuple)
        self.list_workflows_calls = []  # list of kwargs dicts
        self.list_steps_calls = []  # list of workflow_id

    # -- write side: the actions dispatch_action / enqueue_workflow apply --
    def send(self, workflow_id, payload, topic):
        self.sent.append((workflow_id, payload, topic))

    def cancel_workflow(self, workflow_id):
        self.cancelled.append(workflow_id)

    def resume_workflow(self, workflow_id):
        self.resumed.append(workflow_id)

    def fork_workflow(self, workflow_id, start_step):
        self.forked.append((workflow_id, start_step))
        return _Handle(f"{workflow_id}-fork")

    def enqueue(self, options, *args):
        self.enqueued.append((options, args))
        return _Handle(options["workflow_id"])

    # -- read side: the listing helper observes via these --
    def list_workflows(self, status=None, name=None, limit=50, sort_desc=True):
        self.list_workflows_calls.append(
            {"status": status, "name": name, "limit": limit, "sort_desc": sort_desc}
        )
        return list(self.statuses)

    def list_workflow_steps(self, workflow_id):
        self.list_steps_calls.append(workflow_id)
        return list(self.steps.get(workflow_id, []))


def pytest_configure(config):
    """Register the ``integration`` marker (avoids PytestUnknownMarkWarning)."""
    config.addinivalue_line(
        "markers",
        "integration: end-to-end test that spawns a real DBOS worker subprocess.",
    )


@pytest.fixture
def fake_client():
    """A fresh :class:`FakeClient` with no canned results."""
    return FakeClient()
