from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from backend.app.models.applications import ApplicationAudit, FollowUpReminder, TrackedApplication
from backend.app.models.candidate import User, utcnow
from backend.app.models.jobs import Job
from backend.app.schemas.applications import ApplicationStatus
from backend.app.schemas.dashboard import ActivityDay, AnalyticsRead, CalendarEvent, Count
from backend.app.schemas.jobs import Eligibility
from backend.app.services.gmail import as_utc
from backend.app.services.job_eligibility import CandidateQualifications
from backend.app.services.job_matching import assess_job

RESPONSES = {"assessment_received", "interview_scheduled", "rejected", "offer_received"}


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    return (datetime.combine(start, time.min, timezone.utc),
            datetime.combine(end + timedelta(days=1), time.min, timezone.utc))


def _counts(values: Counter) -> list[Count]:
    return [Count(label=key, count=count) for key, count in sorted(values.items(), key=lambda item: (-item[1], item[0]))]


def _source(job: Job) -> str:
    if not job.origins:
        return "Manual"
    board = min(job.origins, key=lambda origin: (origin.discovered_at, origin.board)).board.split(":", 1)[0]
    return {"greenhouse": "Greenhouse", "lever": "Lever", "lever_eu": "Lever EU"}.get(board, board)


def compute_analytics(db: Session, user: User, start: date, end: date, today: date) -> AnalyticsRead:
    low, high = _bounds(start, end)
    captured = db.scalars(select(Job).where(or_(Job.owner_id == user.id, Job.owner_id.is_(None)))
                          .options(selectinload(Job.origins))).all()
    public = {job.identity: job for job in captured if job.owner_id is None}
    personal = {job.identity: job for job in captured if job.owner_id == user.id}
    discovery, submissions, roles, sources = Counter(), Counter(), Counter(), Counter()
    eligible = 0
    candidate = CandidateQualifications(user.profile)
    for identity, visible in (public | personal).items():
        catalog = public.get(identity) if visible.owner_id else None
        first = min(as_utc(visible.discovered_at), as_utc(catalog.discovered_at)) if catalog else as_utc(visible.discovered_at)
        if low <= first < high:
            discovery[first.date()] += 1
            eligible += assess_job(visible, candidate, today, catalog).match.eligibility == Eligibility.ELIGIBLE

    applications = db.execute(select(TrackedApplication, Job).join(Job, TrackedApplication.job_id == Job.id).where(
        TrackedApplication.user_id == user.id, TrackedApplication.submitted_at >= low, TrackedApplication.submitted_at < high,
    )).all()
    observations: dict[str, list[str]] = defaultdict(list)
    ids = [application.id for application, _ in applications]
    if ids:
        timeline = db.scalars(select(ApplicationAudit).where(
            ApplicationAudit.application_id.in_(ids), ApplicationAudit.created_at < high,
            ApplicationAudit.action.in_(["candidate_status_updated", "candidate_status_corrected", "recruiter_response"]),
        ).order_by(ApplicationAudit.id))
        for event in timeline:
            history = observations[event.application_id]
            if event.action == "candidate_status_corrected" and event.before in RESPONSES:
                for index in range(len(history) - 1, -1, -1):
                    if history[index] == event.before:
                        history.pop(index)
                        break
            if event.action == "recruiter_response":
                history.append("reply")
            elif event.after in RESPONSES:
                history.append(event.after)

    outcomes = Counter()
    responses = 0
    for application, job in applications:
        submissions[as_utc(application.submitted_at).date()] += 1
        roles[job.title] += 1
        sources[_source(public.get(job.identity, job))] += 1
        stages = set(observations[application.id])
        responses += bool(stages)
        outcomes.update(stages)
    shortlist = db.scalars(select(ApplicationAudit.application_id).join(TrackedApplication).where(
        TrackedApplication.user_id == user.id, ApplicationAudit.action == "candidate_shortlisted",
        ApplicationAudit.created_at >= low, ApplicationAudit.created_at < high,
    )).all()
    count = len(applications)
    days = [start + timedelta(days=index) for index in range((end - start).days + 1)]
    return AnalyticsRead(
        start=start, end=end, discovered=sum(discovery.values()), eligible=eligible,
        candidate_shortlisted=len(set(shortlist)), submitted=count, recruiter_responses=responses,
        assessments=outcomes["assessment_received"], interviews=outcomes["interview_scheduled"],
        rejections=outcomes["rejected"], offers=outcomes["offer_received"],
        response_rate=responses / count if count else None,
        interview_conversion_rate=outcomes["interview_scheduled"] / count if count else None,
        by_role=_counts(roles), by_source=_counts(sources),
        activity=[ActivityDay(date=day, discovered=discovery[day], submitted=submissions[day]) for day in days],
    )


def calendar_events(db: Session, user_id: str, start: date, end: date) -> list[CalendarEvent]:
    low, high = _bounds(start, end)
    base = select(TrackedApplication, Job).join(Job, TrackedApplication.job_id == Job.id)
    interviews = db.execute(base.where(
        TrackedApplication.user_id == user_id, TrackedApplication.interview_at >= low,
        TrackedApplication.interview_at < high,
        or_(TrackedApplication.status == ApplicationStatus.INTERVIEW, TrackedApplication.interview_at < utcnow()),
    ))
    reminders = db.execute(base.add_columns(FollowUpReminder).join(FollowUpReminder, FollowUpReminder.application_id == TrackedApplication.id).where(
        TrackedApplication.user_id == user_id, FollowUpReminder.status != "dismissed",
        FollowUpReminder.remind_at >= low, FollowUpReminder.remind_at < high,
    ))
    events = [CalendarEvent(application_id=app.id, kind="interview", when=as_utc(app.interview_at),
                            title=job.title, company=job.company) for app, job in interviews]
    events.extend(CalendarEvent(application_id=app.id, kind="follow_up", when=as_utc(remind.remind_at),
                                title=job.title, company=job.company, note=remind.note) for app, job, remind in reminders)
    return sorted(events, key=lambda item: item.when)
