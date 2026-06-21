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

This is an entrypoint script, so it configures logging and installs signal
handlers (SIGINT *and* SIGTERM) so containers stop cleanly; ``DBOS.destroy()``
always runs on shutdown.
"""

import logging
import signal
import threading

from dbos import DBOS, DBOSConfig

import workflows  # noqa: F401  (registers the @DBOS.workflow definitions)

logger = logging.getLogger("worker")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    config: DBOSConfig = {
        "name": workflows.APP_NAME,
        "system_database_url": workflows.SYSTEM_DATABASE_URL,
        "run_admin_server": False,
    }
    DBOS(config=config)

    # A single event that any signal flips to release the main thread. The queue
    # runner / workflow executor run in background threads started by launch().
    stop = threading.Event()

    def _handle_signal(signum: int, _frame: object) -> None:
        logger.info("received %s; shutting down…", signal.Signals(signum).name)
        stop.set()

    # SIGTERM is what orchestrators (Docker, k8s, systemd) send to stop a
    # container; SIGINT is Ctrl+C. Handle both for a graceful shutdown.
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    try:
        DBOS.launch()
        logger.info(
            "DBOS launched. Draining queue '%s' on %s.",
            workflows.QUEUE_NAME,
            workflows.SYSTEM_DATABASE_URL,
        )
        logger.info("Leave this running; press Ctrl+C (or send SIGTERM) to stop.")
        # Block until a signal asks us to stop.
        stop.wait()
    finally:
        logger.info("destroying DBOS runtime…")
        DBOS.destroy()


if __name__ == "__main__":
    main()
