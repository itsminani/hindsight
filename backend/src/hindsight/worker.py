"""The background worker process: computes queued reports until it is told to stop.

Run:  python -m hindsight.worker        (Docker Compose runs it as the "worker" service)

Several workers can run at once: jobs are claimed with FOR UPDATE SKIP LOCKED, so each job
goes to exactly one of them. On SIGTERM (docker stop, a deploy) it finishes the current job
and exits cleanly instead of being killed halfway (Book Ch11: graceful shutdown).
"""

import logging
import signal
import threading

from hindsight.config import get_settings
from hindsight.logging_setup import configure_logging
from hindsight.repositories.db import Database
from hindsight.repositories.postgres import PostgresUnitOfWork
from hindsight.service.report_jobs import ReportProcessor
from hindsight.wiring import market_data_from

log = logging.getLogger("hindsight.worker")


def main() -> None:
    """Wire the worker from settings and loop until SIGTERM or Ctrl+C."""
    settings = get_settings()
    configure_logging(settings.log_level)
    log.info("config loaded", extra={"config": settings.summary()})
    database = Database(settings.require_database_url())

    def uow_factory() -> PostgresUnitOfWork:
        """A new unit of work (one transaction) per use."""
        return PostgresUnitOfWork(database)

    market = market_data_from(settings, uow_factory)
    processor = ReportProcessor(uow_factory, market.prices_for)  # each report uses its requester's key

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    log.info("worker started", extra={"priceSource": market.default.source.value})

    while not stop.is_set():
        try:
            worked = processor.run_once()
        except Exception:
            # One bad job must not kill the worker; it is logged, and the job is retried later.
            log.exception("job crashed")
            worked = False
        if not worked:
            stop.wait(settings.worker_poll_seconds)  # idle: wait, but wake up at once on SIGTERM

    database.dispose()
    log.info("worker stopped")


if __name__ == "__main__":
    main()
