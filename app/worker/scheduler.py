"""Background scheduler: ``python -m app.worker.scheduler``.

Runs the daily pipeline on ``ENGAGEIQ_SYNC_CRON`` (default 07:30 Mon-Fri) in
``ENGAGEIQ_SYNC_TIMEZONE``. Retries failed runs with backoff. Swap for Celery + Redis later by
calling ``SyncPortfolioUseCase.execute`` from a Celery task - the use case is framework-free.
"""

from __future__ import annotations

import logging
import time

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from app.bootstrap import Container, build_container

logger = logging.getLogger("engageiq.worker")


def run_with_retry(container: Container, attempts: int = 3, backoff_seconds: float = 60) -> None:
    for attempt in range(1, attempts + 1):
        try:
            result = container.run_daily(trigger="scheduled")
        except Exception:
            logger.exception("Scheduled sync crashed (attempt %s/%s)", attempt, attempts)
        else:
            failed = [p.project_code for p in result.projects if not p.ok]
            if not failed:
                logger.info("Scheduled sync %s succeeded", result.run_id)
                return
            logger.warning("Scheduled sync %s had failures: %s", result.run_id, failed)
        if attempt < attempts:
            time.sleep(backoff_seconds * attempt)


def main() -> None:
    container = build_container()
    settings = container.settings
    scheduler = BlockingScheduler(timezone=settings.sync_timezone)
    scheduler.add_job(
        run_with_retry,
        CronTrigger.from_crontab(settings.sync_cron, timezone=settings.sync_timezone),
        args=[container],
        id="daily_sync",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    logger.info("Scheduler started: cron '%s' (%s)", settings.sync_cron, settings.sync_timezone)
    scheduler.start()


if __name__ == "__main__":
    main()
