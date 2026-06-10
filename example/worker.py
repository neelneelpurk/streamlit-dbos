"""DBOS worker process for the streamlit-dbos demo.

Run this *before* (and alongside) the Streamlit app::

    python example/worker.py

It launches the DBOS runtime, which creates/migrates the system database,
drains the ``hitl_queue``, and durably executes the workflows defined in
``workflows.py``. The Streamlit app (``app.py``) then connects to the same
system database with a ``DBOSClient`` to enqueue and drive these workflows.

Leave this running — workflows block durably waiting for human input, and the
worker is what actually executes them (and resumes them after the human
responds).
"""

from dbos import DBOS, DBOSConfig

import workflows  # noqa: F401  (registers the @DBOS.workflow definitions)


def main() -> None:
    config: DBOSConfig = {
        "name": workflows.APP_NAME,
        "system_database_url": workflows.SYSTEM_DATABASE_URL,
        "run_admin_server": False,
    }
    DBOS(config=config)
    DBOS.launch()
    print(
        f"[worker] DBOS launched. Draining queue '{workflows.QUEUE_NAME}' on "
        f"{workflows.SYSTEM_DATABASE_URL}.\n[worker] Leave this running; press Ctrl+C to stop."
    )
    # Block forever; the queue runner / workflow executor live in background
    # threads started by launch().
    try:
        import threading

        threading.Event().wait()
    except KeyboardInterrupt:
        print("\n[worker] shutting down…")
        DBOS.destroy()


if __name__ == "__main__":
    main()
