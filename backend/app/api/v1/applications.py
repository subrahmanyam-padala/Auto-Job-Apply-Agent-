from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Body, Header, HTTPException, Query, Response
from sqlalchemy import and_, select

from backend.app.api.v1.gmail import GmailDep, gmail_errors
from backend.app.api.v1.jobs import DbDep, UserDep
from backend.app.models.applications import ApplicationAudit, DeliveryDraft, SubmissionAttempt, TrackedApplication
from backend.app.models.jobs import Job
from backend.app.models.preparations import ApplicationPreparation, PreparationVersion
from backend.app.schemas.applications import (
    ApplicationCreate, ApplicationRead, ApplicationStatus, ApprovedPreparationRead, AttemptRead, AuditRead,
    DeliveryCreate, DeliveryRead, DraftSelection, Note, OutcomeUpdate, ReminderCreate, ReminderRead,
    SubmissionConfirmation,
)
from backend.app.schemas.preparations import PreparationStatus
from backend.app.services.application_preparation import visible_job
from backend.app.services.application_tracking import (
    ApplicationConflict, approve_delivery, confirm_submission, create_delivery, draft_for, latest_attempt,
    owned_application, record_recruiter_response, shortlist, submit_email, track_application, update_outcome,
)
from backend.app.services.follow_up import dismiss_reminder, due_reminders, reminder_for, reminder_response, schedule_reminder
from backend.app.services.gmail import as_utc

router = APIRouter(prefix="/applications", tags=["application tracking"])
APPROVAL_QUEUE_STATUSES = (
    ApplicationStatus.AWAITING_APPROVAL, ApplicationStatus.APPROVED,
    ApplicationStatus.ATTEMPTED, ApplicationStatus.FAILED,
)


@contextmanager
def application_errors():
    with gmail_errors():
        try:
            yield
        except ApplicationConflict as exc:
            raise HTTPException(409, str(exc)) from exc


def _owned(db: DbDep, application_id: str, user: UserDep, *, lock=False) -> TrackedApplication:
    application = owned_application(db, application_id, user.id, lock=lock)
    if application is None:
        raise HTTPException(404, "Application not found.")
    return application


def _preview(draft: DeliveryDraft) -> DeliveryRead:
    return DeliveryRead(
        id=draft.id, preparation_id=draft.preparation_id, resume_version=draft.resume_version,
        created_at=draft.created_at, channel=draft.channel, **draft.preview,
    )


def _response(db: DbDep, application: TrackedApplication) -> ApplicationRead:
    draft = draft_for(db, application, application.draft_id)
    job = db.get(Job, application.job_id)
    return ApplicationRead(
        id=application.id, job_id=application.job_id, status=application.status, draft=_preview(draft) if draft else None,
        job_title=job.title if job else None, company=job.company if job else None,
        approved_draft_id=application.approved_draft_id,
        submitted_at=as_utc(application.submitted_at) if application.submitted_at else None,
        interview_at=as_utc(application.interview_at) if application.interview_at else None,
        submission_source=application.submission_source, submission_reference=application.submission_reference,
        latest_attempt=latest_attempt(db, application), created_at=application.created_at,
    )


@router.post("", response_model=ApplicationRead, status_code=201)
def create_application(payload: ApplicationCreate, user: UserDep, db: DbDep, response: Response) -> ApplicationRead:
    job = visible_job(db, payload.job_id, user.id)
    if job is None:
        raise HTTPException(404, "Job not found.")
    application, created = track_application(db, job, user)
    if not created:
        response.status_code = 200
    return _response(db, application)


@router.get("", response_model=list[ApplicationRead])
def list_applications(user: UserDep, db: DbDep, status: ApplicationStatus | None = None,
                      offset: Annotated[int, Query(ge=0)] = 0,
                      limit: Annotated[int, Query(ge=1, le=50)] = 20,
                      approval_queue: bool = False) -> list[ApplicationRead]:
    stmt = select(TrackedApplication).where(TrackedApplication.user_id == user.id)
    if status is not None:
        stmt = stmt.where(TrackedApplication.status == status)
    if approval_queue:
        stmt = stmt.where(TrackedApplication.status.in_(APPROVAL_QUEUE_STATUSES))
    applications = db.scalars(stmt.order_by(
        TrackedApplication.created_at.desc(), TrackedApplication.id,
    ).offset(offset).limit(limit))
    return [_response(db, app) for app in applications]


@router.get("/reminders", response_model=list[ReminderRead])
def list_due(user: UserDep, db: DbDep, limit: Annotated[int, Query(ge=1, le=100)] = 30) -> list[ReminderRead]:
    return due_reminders(db, user.id, limit)


@router.get("/{application_id}", response_model=ApplicationRead)
def get_application(application_id: str, user: UserDep, db: DbDep) -> ApplicationRead:
    return _response(db, _owned(db, application_id, user))


@router.get("/{application_id}/approved-preparations", response_model=list[ApprovedPreparationRead])
def approved_preparations(application_id: str, user: UserDep, db: DbDep) -> list[ApprovedPreparationRead]:
    application = _owned(db, application_id, user)
    # A preparation can predate the public catalog entry for the same vacancy.
    rows = db.execute(
        select(ApplicationPreparation.id, Job.title, PreparationVersion.number)
        .select_from(ApplicationPreparation)
        .join(Job, Job.id == ApplicationPreparation.job_id)
        .join(PreparationVersion, and_(
            PreparationVersion.preparation_id == ApplicationPreparation.id,
            PreparationVersion.number == ApplicationPreparation.approved_version,
        ))
        .where(ApplicationPreparation.user_id == user.id, Job.identity == application.vacancy_key,
               ApplicationPreparation.status == PreparationStatus.APPROVED)
        .order_by(ApplicationPreparation.created_at.desc(), ApplicationPreparation.id)
    )
    return [
        ApprovedPreparationRead(id=prep_id, job_title=title, approved_version=number)
        for prep_id, title, number in rows
    ]


@router.post("/{application_id}/shortlist", response_model=ApplicationRead)
def shortlist_application(application_id: str, user: UserDep, db: DbDep) -> ApplicationRead:
    application = _owned(db, application_id, user, lock=True)
    with application_errors():
        shortlist(db, application, user)
    return _response(db, application)


@router.post("/{application_id}/drafts", response_model=ApplicationRead, status_code=201)
def draft_application(application_id: str, payload: DeliveryCreate, user: UserDep, db: DbDep) -> ApplicationRead:
    application = _owned(db, application_id, user, lock=True)
    with application_errors():
        create_delivery(db, application, user, payload)
    return _response(db, application)


@router.get("/{application_id}/drafts/{draft_id}/resume.pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}}})
def get_resume(application_id: str, draft_id: str, user: UserDep, db: DbDep) -> Response:
    application = _owned(db, application_id, user)
    draft = draft_for(db, application, draft_id, include_pdf=True)
    if draft is None:
        raise HTTPException(404, "Delivery draft not found.")
    filename = draft.preview["attachment"]["filename"]
    return Response(draft.resume_pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "private, no-store",
    })


@router.post("/{application_id}/approve", response_model=ApplicationRead)
def approve_application(application_id: str, payload: DraftSelection, user: UserDep, db: DbDep) -> ApplicationRead:
    application = _owned(db, application_id, user, lock=True)
    with application_errors():
        approve_delivery(db, application, user, payload.draft_id)
    return _response(db, application)


@router.post("/{application_id}/submit", response_model=ApplicationRead)
def send_application(application_id: str, payload: DraftSelection, user: UserDep, db: DbDep, gmail: GmailDep,
                     idempotency_key: Annotated[str, Header(
                         alias="Idempotency-Key", pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$",
                     )]) -> ApplicationRead:
    application = _owned(db, application_id, user, lock=True)
    with application_errors():
        result = submit_email(db, application, user, payload.draft_id, idempotency_key, gmail)
    if result is None:
        raise HTTPException(404, "Application not found.")
    return _response(db, result)


@router.post("/{application_id}/confirm-submission", response_model=ApplicationRead)
def confirm_application(application_id: str, payload: SubmissionConfirmation, user: UserDep,
                        db: DbDep) -> ApplicationRead:
    application = _owned(db, application_id, user, lock=True)
    with application_errors():
        confirm_submission(db, application, payload)
    return _response(db, application)


@router.patch("/{application_id}/outcome", response_model=ApplicationRead)
def correct_outcome(application_id: str, payload: OutcomeUpdate, user: UserDep, db: DbDep) -> ApplicationRead:
    application = _owned(db, application_id, user, lock=True)
    with application_errors():
        update_outcome(db, application, payload)
    return _response(db, application)


@router.get("/{application_id}/audit", response_model=list[AuditRead])
def audit_log(application_id: str, user: UserDep, db: DbDep, offset: Annotated[int, Query(ge=0)] = 0,
              limit: Annotated[int, Query(ge=1, le=100)] = 50) -> list[ApplicationAudit]:
    application = _owned(db, application_id, user)
    return list(db.scalars(select(ApplicationAudit).where(
        ApplicationAudit.application_id == application.id,
    ).order_by(ApplicationAudit.id).offset(offset).limit(limit)))


@router.get("/{application_id}/attempts", response_model=list[AttemptRead])
def attempts(application_id: str, user: UserDep, db: DbDep) -> list[SubmissionAttempt]:
    application = _owned(db, application_id, user)
    return list(db.scalars(select(SubmissionAttempt).where(
        SubmissionAttempt.application_id == application.id,
    ).order_by(SubmissionAttempt.number)))


@router.post("/{application_id}/responses", response_model=ApplicationRead)
def add_response(application_id: str, user: UserDep, db: DbDep, note: Annotated[Note, Body(embed=True)]) -> ApplicationRead:
    application = _owned(db, application_id, user, lock=True)
    with application_errors():
        record_recruiter_response(db, application, note)
    return _response(db, application)


@router.put("/{application_id}/reminder", response_model=ReminderRead)
def set_reminder(application_id: str, payload: ReminderCreate, user: UserDep, db: DbDep) -> ReminderRead:
    application = _owned(db, application_id, user, lock=True)
    with application_errors():
        return reminder_response(schedule_reminder(db, application, payload))


@router.get("/{application_id}/reminder", response_model=ReminderRead)
def get_reminder(application_id: str, user: UserDep, db: DbDep) -> ReminderRead:
    application = _owned(db, application_id, user)
    reminder = reminder_for(db, application.id)
    if reminder is None:
        raise HTTPException(404, "Follow-up reminder not found.")
    return reminder_response(reminder)


@router.delete("/{application_id}/reminder", status_code=204)
def complete_reminder(application_id: str, user: UserDep, db: DbDep) -> Response:
    application = _owned(db, application_id, user, lock=True)
    reminder = reminder_for(db, application.id)
    if reminder is not None:
        dismiss_reminder(db, application, reminder)
    return Response(status_code=204)
