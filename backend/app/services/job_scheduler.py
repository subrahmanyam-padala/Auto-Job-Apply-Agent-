import argparse
import logging
from datetime import datetime, timezone

import httpx
from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.config import Settings, get_settings
from backend.app.db.session import SessionLocal
from backend.app.services.job_discovery import refresh_board
from backend.app.services.job_sources import JobSourceError, adapter_for

logger = logging.getLogger(__name__)


def discover_once(settings: Settings) -> int:
    failures = 0
    with httpx.Client(timeout=15, follow_redirects=False) as client:
        for board in settings.JOB_DISCOVERY_BOARDS:
            try:
                with SessionLocal() as db:
                    imported = refresh_board(db, board, adapter_for(board, client))
                    logger.info("Refreshed %s with %s open postings.", board.key, imported)
            except JobSourceError as exc:
                logger.warning("Discovery failed for %s. %s", board.key, exc)
                failures += 1
            except SQLAlchemyError as exc:
                logger.error("Could not persist postings for %s (%s).", board.key, type(exc).__name__)
                failures += 1
    return failures


def build_scheduler(settings: Settings) -> BlockingScheduler:
    scheduler = BlockingScheduler(timezone=timezone.utc)
    scheduler.add_job(
        discover_once, "interval", args=[settings], minutes=settings.JOB_DISCOVERY_INTERVAL_MINUTES,
        max_instances=1, coalesce=True, next_run_time=datetime.now(timezone.utc), id="job-discovery",
    )
    return scheduler


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh configured public job boards.")
    parser.add_argument("--once", action="store_true", help="Refresh each board once and exit.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    if not settings.JOB_DISCOVERY_BOARDS:
        parser.error("Configure JOB_DISCOVERY_BOARDS before starting discovery.")
    if args.once:
        return int(discover_once(settings) > 0)
    if not settings.JOB_DISCOVERY_ENABLED:
        parser.error("Set JOB_DISCOVERY_ENABLED=true to start scheduled discovery.")
    try:
        build_scheduler(settings).start()
    except (KeyboardInterrupt, SystemExit):
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
