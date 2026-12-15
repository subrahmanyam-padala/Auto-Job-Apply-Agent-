from datetime import date, timedelta

from fastapi import APIRouter, HTTPException

from backend.app.api.v1.jobs import DbDep, UserDep
from backend.app.core.config import get_settings
from backend.app.models.candidate import utcnow
from backend.app.models.operations import BackgroundRun
from backend.app.schemas.dashboard import AnalyticsRead, BackgroundStatus, CalendarEvent
from backend.app.services.analytics import calendar_events, compute_analytics
from backend.app.services.gmail import as_utc

router = APIRouter(tags=["dashboard"])


def date_window(start: date, end: date) -> None:
    if not (date(1900, 1, 1) <= start <= end < date.max) or (end - start).days >= 366:
        raise HTTPException(422, "Choose a valid date range of at most 366 days.")


@router.get("/analytics", response_model=AnalyticsRead)
def analytics(user: UserDep, db: DbDep, start: date | None = None, end: date | None = None) -> AnalyticsRead:
    today = utcnow().date()
    end = end or today
    if end < date(1900, 1, 1) or end > today:
        raise HTTPException(422, "End the analytics window between 1900 and today.")
    start = start or end - timedelta(days=29)
    date_window(start, end)
    return compute_analytics(db, user, start, end, today)


@router.get("/calendar", response_model=list[CalendarEvent])
def calendar(user: UserDep, db: DbDep, start: date, end: date) -> list[CalendarEvent]:
    date_window(start, end)
    return calendar_events(db, user.id, start, end)


@router.get("/background", response_model=list[BackgroundStatus])
def background(user: UserDep, db: DbDep) -> list[BackgroundStatus]:
    settings = get_settings()
    result = []
    for name, enabled, minutes in (
        ("job_discovery", settings.JOB_DISCOVERY_ENABLED and bool(settings.JOB_DISCOVERY_BOARDS),
         settings.JOB_DISCOVERY_INTERVAL_MINUTES),
        ("follow_ups", True, 1),
    ):
        run = db.get(BackgroundRun, name)
        status = "disabled" if not enabled else run.status if run else "waiting"
        if run and enabled and utcnow() - as_utc(run.finished_at or run.started_at) > timedelta(minutes=minutes + 5):
            status = "stale"
        result.append(BackgroundStatus(name=name, status=status, started_at=run.started_at if run else None,
                                       finished_at=run.finished_at if run else None))
    return result
