import json
import logging
from datetime import timezone

from apscheduler.schedulers.blocking import BlockingScheduler

from backend.app.core.config import get_settings
from backend.app.db.session import SessionLocal
from backend.app.models.candidate import utcnow
from backend.app.models.operations import BackgroundRun
from backend.app.services.follow_up import tick
from backend.app.services.job_scheduler import discover_once

logger = logging.getLogger(__name__)


def monitored(name, task):
    with SessionLocal() as db:
        run = db.get(BackgroundRun, name) or BackgroundRun(name=name)
        run.status = "running"
        run.started_at = utcnow()
        run.finished_at = None
        db.add(run)
        db.commit()
    outcome = "failed"
    try:
        outcome = "failed" if task() else "succeeded"
    except Exception as exc:
        logger.error(json.dumps({"event": "background_failure", "task": name, "error_type": type(exc).__name__}))
    finally:
        with SessionLocal() as db:
            run = db.get(BackgroundRun, name)
            run.status = outcome
            run.finished_at = utcnow()
            db.commit()
        logger.info(json.dumps({"event": "background_run", "task": name, "status": outcome}))


def scheduler() -> BlockingScheduler:
    settings = get_settings()
    result = BlockingScheduler(timezone=timezone.utc)
    result.add_job(monitored, "interval", args=["follow_ups", tick], minutes=1, id="follow_ups",
                   next_run_time=utcnow(), coalesce=True, max_instances=1)
    if settings.JOB_DISCOVERY_ENABLED and settings.JOB_DISCOVERY_BOARDS:
        result.add_job(monitored, "interval", args=["job_discovery", lambda: discover_once(settings)],
                       minutes=settings.JOB_DISCOVERY_INTERVAL_MINUTES, id="job_discovery",
                       next_run_time=utcnow(), coalesce=True, max_instances=1)
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    scheduler().start()
