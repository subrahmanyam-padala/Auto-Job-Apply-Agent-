import argparse
import logging
from datetime import datetime, timezone

from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.app.db.session import SessionLocal
from backend.app.models.applications import FollowUpReminder, GmailGrant, TrackedApplication
from backend.app.models.candidate import utcnow
from backend.app.schemas.applications import ReminderCreate, ReminderRead
from backend.app.services.application_tracking import ApplicationConflict, audit
from backend.app.services.gmail import as_utc

logger = logging.getLogger(__name__)


def reminder_for(db: Session, application_id: str) -> FollowUpReminder | None:
    return db.scalar(select(FollowUpReminder).where(FollowUpReminder.application_id == application_id))


def reminder_response(reminder: FollowUpReminder, now: datetime | None = None) -> ReminderRead:
    result = ReminderRead.model_validate(reminder)
    result.remind_at = as_utc(reminder.remind_at)
    if result.status == "scheduled" and result.remind_at <= (now or utcnow()):
        result.status = "due"
    return result


def schedule_reminder(db: Session, application: TrackedApplication, payload: ReminderCreate) -> FollowUpReminder:
    if not application.submitted_at:
        raise ApplicationConflict("Record a confirmed submission first.")
    if payload.remind_at <= utcnow():
        raise ApplicationConflict("Choose a follow-up time in the future.")
    reminder = reminder_for(db, application.id)
    if reminder is None:
        reminder = FollowUpReminder(application_id=application.id)
        db.add(reminder)
    reminder.remind_at = as_utc(payload.remind_at)
    reminder.note = payload.note
    reminder.status = "scheduled"
    audit(db, application, "follow_up_scheduled", reminder.remind_at.isoformat())
    db.commit()
    return reminder


def dismiss_reminder(db: Session, application: TrackedApplication, reminder: FollowUpReminder) -> None:
    if reminder.status != "dismissed":
        reminder.status = "dismissed"
        audit(db, application, "follow_up_dismissed")
        db.commit()


def due_reminders(db: Session, user_id: str, limit: int) -> list[ReminderRead]:
    now = utcnow()
    items = db.scalars(select(FollowUpReminder).join(TrackedApplication).where(
        TrackedApplication.user_id == user_id, FollowUpReminder.status != "dismissed",
        FollowUpReminder.remind_at <= now,
    ).order_by(FollowUpReminder.remind_at, FollowUpReminder.id).limit(limit))
    return [reminder_response(item, now) for item in items]


def update_due(db: Session, now: datetime) -> int:
    marked = db.execute(update(FollowUpReminder).where(
        FollowUpReminder.status == "scheduled", FollowUpReminder.remind_at <= now,
    ).values(status="due").execution_options(synchronize_session=False))
    db.execute(delete(GmailGrant).where(GmailGrant.expires_at <= now)
               .execution_options(synchronize_session=False))
    db.commit()
    return marked.rowcount


def tick() -> None:
    with SessionLocal() as db:
        count = update_due(db, utcnow())
    if count:
        logger.info("Marked %s follow-up reminders as due.", count)


def build_scheduler() -> BlockingScheduler:
    scheduler = BlockingScheduler(timezone=timezone.utc)
    scheduler.add_job(tick, "interval", minutes=1, max_instances=1, coalesce=True,
                      next_run_time=utcnow(), id="application-follow-ups")
    return scheduler


def main() -> None:
    parser = argparse.ArgumentParser(description="Process application follow-up reminders.")
    parser.add_argument("--once", action="store_true", help="Process due reminders once and exit.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.once:
        tick()
        return
    try:
        build_scheduler().start()
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    main()
