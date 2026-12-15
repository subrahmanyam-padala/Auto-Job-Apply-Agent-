import hashlib
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from backend.app.models.applications import (
    ApplicationAudit, DeliveryDraft, GmailConnection, SubmissionAttempt, TrackedApplication,
)
from backend.app.models.candidate import User, new_uuid, utcnow
from backend.app.models.jobs import Job
from backend.app.models.preparations import PreparationVersion
from backend.app.schemas.applications import (
    ApplicationStatus as Status, DeliveryCreate, OutcomeUpdate, SubmissionConfirmation,
)
from backend.app.schemas.jobs import Eligibility
from backend.app.schemas.preparations import PreparationStatus
from backend.app.services.application_materials import UnsupportedClaimError
from backend.app.services.application_preparation import PreparationConflict, check_version, find_preparation
from backend.app.services.gmail import GmailAuthorizationError, GmailClient, as_utc, make_email
from backend.app.services.job_eligibility import CandidateQualifications
from backend.app.services.job_matching import assess_job
from backend.app.services.resume_document import render_resume_pdf

MAX_ATTEMPTS = 3


class ApplicationConflict(ValueError):
    pass


def owned_application(db: Session, application_id: str, user_id: str, *, lock: bool = False) -> TrackedApplication | None:
    stmt = select(TrackedApplication).where(
        TrackedApplication.id == application_id, TrackedApplication.user_id == user_id,
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return db.scalar(stmt)


def draft_for(db: Session, application: TrackedApplication, draft_id: str | None,
              *, include_pdf: bool = False) -> DeliveryDraft | None:
    if draft_id is None:
        return None
    stmt = select(DeliveryDraft).where(
        DeliveryDraft.application_id == application.id, DeliveryDraft.id == draft_id,
    )
    return db.scalar(stmt if include_pdf else stmt.options(defer(DeliveryDraft.resume_pdf)))


def latest_attempt(db: Session, application: TrackedApplication) -> SubmissionAttempt | None:
    return db.scalar(select(SubmissionAttempt).where(
        SubmissionAttempt.application_id == application.id,
    ).order_by(SubmissionAttempt.number.desc()).limit(1))


def audit(db: Session, application: TrackedApplication, action: str, detail: str = "",
          *, status: Status | None = None) -> None:
    before = application.status
    if status is not None:
        application.status = status
    db.add(ApplicationAudit(
        application_id=application.id, action=action, before=before, after=application.status, detail=detail,
    ))


def _catalog(db: Session, job: Job) -> Job | None:
    if job.owner_id is None:
        return job
    return db.scalar(select(Job).where(Job.identity == job.identity, Job.owner_id.is_(None)))


def _job_and_eligibility(db: Session, job: Job, user: User) -> tuple[Job, Eligibility]:
    catalog = _catalog(db, job)
    effective = job
    if job.owner_id is None:
        effective = db.scalar(select(Job).where(Job.identity == job.identity, Job.owner_id == user.id)) or job
    match = assess_job(effective, CandidateQualifications(user.profile), utcnow().date(),
                       catalog if effective.owner_id else None).match
    return catalog or job, match.eligibility


def _job(db: Session, application: TrackedApplication) -> Job:
    job = db.get(Job, application.job_id)
    if job is None:
        raise ApplicationConflict("The vacancy is no longer available.")
    return job


def track_application(db: Session, job: Job, user: User) -> tuple[TrackedApplication, bool]:
    stmt = select(TrackedApplication).where(
        TrackedApplication.user_id == user.id, TrackedApplication.vacancy_key == job.identity,
    )
    existing = db.scalar(stmt)
    if existing is not None:
        return existing, False
    parent, eligibility = _job_and_eligibility(db, job, user)
    application = TrackedApplication(
        job_id=parent.id, user_id=user.id, vacancy_key=job.identity, status=Status.DISCOVERED,
    )
    try:
        with db.begin_nested():
            db.add(application)
            db.flush()
    except IntegrityError:
        existing = db.scalar(stmt)
        if existing is None:
            raise
        return existing, False
    db.add(ApplicationAudit(
        application_id=application.id, action="discovered", before=None, after=Status.DISCOVERED,
        detail="Candidate started tracking this vacancy.",
    ))
    if eligibility == Eligibility.ELIGIBLE:
        audit(db, application, "eligibility_checked", status=Status.ELIGIBLE)
    db.commit()
    return application, True


def shortlist(db: Session, application: TrackedApplication, user: User) -> None:
    if application.status == Status.SHORTLISTED:
        return
    if application.status not in {Status.DISCOVERED, Status.ELIGIBLE}:
        raise ApplicationConflict("This application has already moved past shortlisting.")
    _, eligibility = _job_and_eligibility(db, _job(db, application), user)
    if eligibility == Eligibility.INELIGIBLE:
        raise ApplicationConflict("The vacancy is closed or has an unmet mandatory requirement.")
    if application.status == Status.DISCOVERED and eligibility == Eligibility.ELIGIBLE:
        audit(db, application, "eligibility_checked", status=Status.ELIGIBLE)
    audit(db, application, "candidate_shortlisted", status=Status.SHORTLISTED)
    db.commit()


def _approved_materials(db: Session, app: TrackedApplication, user: User, preparation_id: str,
                        number: int | None = None):
    preparation = find_preparation(db, preparation_id, user.id, lock=True)
    if preparation is None:
        raise ApplicationConflict("Choose an approved preparation for this vacancy.")
    job = db.get(Job, preparation.job_id)
    if job is None or app.vacancy_key != job.identity:
        raise ApplicationConflict("Choose an approved preparation for this vacancy.")
    version_number = preparation.approved_version
    if (preparation.status != PreparationStatus.APPROVED or not version_number
            or (number is not None and number != version_number)):
        raise ApplicationConflict("Approve the current resume version in application preparation first.")
    version = db.get(PreparationVersion, (preparation.id, version_number))
    if version is None:
        raise ApplicationConflict("The approved resume version is unavailable.")
    try:
        materials, _ = check_version(db, preparation, version, user)
    except (PreparationConflict, UnsupportedClaimError) as exc:
        raise ApplicationConflict(str(exc)) from exc
    return version, materials


def _attachment(filename: str, content_type: str, data: bytes) -> dict:
    return {"filename": filename, "content_type": content_type, "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


def _sender(db: Session, user_id: str) -> GmailConnection:
    connection = db.get(GmailConnection, user_id, with_for_update=True, populate_existing=True)
    if connection is None:
        raise ApplicationConflict("Connect and confirm a Gmail account first.")
    return connection


def _manual_url(db: Session, application: TrackedApplication) -> str:
    job = _job(db, application)
    url = (_catalog(db, job) or job).application_url
    if not url:
        raise ApplicationConflict("This vacancy has no saved application link.")
    return url


def create_delivery(db: Session, application: TrackedApplication, user: User, payload: DeliveryCreate) -> DeliveryDraft:
    if application.submitted_at or application.status == Status.ATTEMPTED:
        raise ApplicationConflict("This application has already been submitted or its outcome needs confirmation.")
    version, materials = _approved_materials(db, application, user, payload.preparation_id)
    if payload.channel == "gmail":
        sender = _sender(db, user.id)
        portal_url = None
    else:
        sender = None
        portal_url = _manual_url(db, application)
    try:
        pdf = render_resume_pdf(materials.resume)
    except ValueError as exc:
        raise ApplicationConflict(str(exc)) from exc
    if len(pdf) > 20 * 1024 * 1024:
        raise ApplicationConflict("The resume exceeds the application attachment size limit.")
    cover = materials.cover_letter.body if materials.cover_letter else None
    preview = {
        "sender": sender.email if sender else None, "recipient": str(payload.recipient) if payload.recipient else None,
        "subject": materials.email.subject if sender else None, "body": materials.email.body if sender else None,
        "cover_letter": cover, "form_answers": [answer.model_dump(mode="json") for answer in materials.form_answers],
        "application_url": portal_url, "attachment": _attachment(f"resume-v{version.number}.pdf", "application/pdf", pdf),
        "cover_letter_attachment": _attachment("cover-letter.txt", "text/plain", cover.encode()) if cover and sender else None,
    }
    draft = DeliveryDraft(
        id=new_uuid(), application_id=application.id, preparation_id=version.preparation_id, resume_version=version.number,
        channel=payload.channel, sender_subject=sender.subject if sender else None, preview=preview, resume_pdf=pdf,
    )
    db.add(draft)
    application.draft_id = draft.id
    application.approved_draft_id = None
    audit(db, application, "delivery_prepared", draft.id, status=Status.PREPARED)
    audit(db, application, "approval_requested", draft.id, status=Status.AWAITING_APPROVAL)
    db.commit()
    return draft


def _validate_delivery(db: Session, application: TrackedApplication, draft: DeliveryDraft, user: User) -> GmailConnection | None:
    _, materials = _approved_materials(db, application, user, draft.preparation_id, draft.resume_version)
    attachment = _attachment(f"resume-v{draft.resume_version}.pdf", "application/pdf", draft.resume_pdf)
    if attachment != draft.preview["attachment"]:
        raise ApplicationConflict("The resume attachment changed. Create and approve a new draft.")
    cover = materials.cover_letter.body if materials.cover_letter else None
    if (draft.preview["cover_letter"] != cover or draft.preview["form_answers"] != [
        answer.model_dump(mode="json") for answer in materials.form_answers
    ]):
        raise ApplicationConflict("The application materials changed. Create and approve a new draft.")
    if draft.channel == "manual":
        if draft.preview["application_url"] != _manual_url(db, application):
            raise ApplicationConflict("The application link changed. Create and approve a new draft.")
        return None
    sender = _sender(db, user.id)
    if sender.subject != draft.sender_subject or sender.email != draft.preview["sender"]:
        raise ApplicationConflict("The Gmail sender changed. Create and approve a new draft.")
    if (materials.email.subject, materials.email.body) != (draft.preview["subject"], draft.preview["body"]):
        raise ApplicationConflict("The message changed. Create and approve a new draft.")
    if cover and draft.preview["cover_letter_attachment"] != _attachment("cover-letter.txt", "text/plain", cover.encode()):
        raise ApplicationConflict("The cover letter attachment changed. Create and approve a new draft.")
    return sender


def _active_draft(db: Session, application: TrackedApplication, draft_id: str) -> DeliveryDraft:
    if application.draft_id != draft_id or (draft := draft_for(db, application, draft_id, include_pdf=True)) is None:
        raise ApplicationConflict("Use the currently displayed delivery draft.")
    return draft


def approve_delivery(db: Session, application: TrackedApplication, user: User, draft_id: str) -> None:
    draft = _active_draft(db, application, draft_id)
    if application.status == Status.APPROVED and application.approved_draft_id == draft.id:
        _validate_delivery(db, application, draft, user)
        return
    if application.status != Status.AWAITING_APPROVAL:
        raise ApplicationConflict("Only a draft awaiting approval can be approved.")
    _validate_delivery(db, application, draft, user)
    application.approved_draft_id = draft.id
    audit(db, application, "delivery_approved", draft.id, status=Status.APPROVED)
    db.commit()


def _record_submitted(db: Session, application: TrackedApplication, source: str,
                      reference: str, occurred_at: datetime | None = None) -> None:
    application.submitted_at = as_utc(occurred_at) if occurred_at else utcnow()
    application.submission_source = source
    application.submission_reference = reference
    audit(db, application, "submission_confirmed", source, status=Status.SUBMITTED)


def submit_email(db: Session, application: TrackedApplication, user: User, draft_id: str,
                 key: str, gmail: GmailClient) -> TrackedApplication | None:
    previous_key = db.scalar(select(SubmissionAttempt).where(
        SubmissionAttempt.application_id == application.id, SubmissionAttempt.idempotency_key == key,
    ))
    if previous_key:
        if previous_key.draft_id != draft_id:
            raise ApplicationConflict("This idempotency key was used for another draft.")
        return application
    if application.submitted_at or application.status == Status.ATTEMPTED:
        raise ApplicationConflict("This application is already submitted or requires confirmation of its previous attempt.")
    draft = _active_draft(db, application, draft_id)
    if draft.channel != "gmail" or application.approved_draft_id != draft.id:
        raise ApplicationConflict("Approve this Gmail draft before sending.")
    previous = latest_attempt(db, application)
    number = previous.number + 1 if previous else 1
    if number > MAX_ATTEMPTS:
        raise ApplicationConflict("This vacancy has reached its email attempt limit.")
    if previous and previous.retry_at and utcnow() < as_utc(previous.retry_at):
        raise ApplicationConflict("Wait until the recorded retry time before trying again.")
    if application.status == Status.FAILED and (previous is None or not previous.retry_at):
        raise ApplicationConflict("This failure cannot be retried. Check the recorded attempt.")
    if application.status not in {Status.APPROVED, Status.FAILED}:
        raise ApplicationConflict("Approve this Gmail draft before sending.")
    sender = _validate_delivery(db, application, draft, user)
    if sender is None:
        raise GmailAuthorizationError("Connect and confirm a Gmail account first.")
    if sender.rate_limited_until and utcnow() < as_utc(sender.rate_limited_until):
        resume_at = as_utc(sender.rate_limited_until).isoformat()
        raise ApplicationConflict(f"Gmail has asked this mailbox to wait until {resume_at}.")
    message_id = f"<{application.id}@job-agent.invalid>"
    raw = make_email(draft, message_id)
    access_token = gmail.access_token(sender)
    sender_subject = sender.subject
    application_id = application.id
    user_id = user.id
    attempt_id = new_uuid()
    db.add(SubmissionAttempt(
        id=attempt_id, application_id=application_id, draft_id=draft.id, idempotency_key=key, number=number,
        outcome="started", message_id=message_id,
    ))
    audit(db, application, "submission_attempted", f"Attempt {number}.", status=Status.ATTEMPTED)
    db.commit()

    outcome = gmail.send(access_token, raw)
    application = owned_application(db, application_id, user_id, lock=True)
    attempt = db.get(SubmissionAttempt, attempt_id)
    if application is None or attempt is None:
        return None
    attempt.outcome = outcome.outcome
    attempt.error_code = outcome.code
    attempt.provider_message_id = outcome.provider_id
    attempt.finished_at = utcnow()
    if outcome.outcome == "accepted" and outcome.provider_id:
        if application.submitted_at:
            audit(db, application, "provider_confirmed_later", f"Attempt {number}.")
        else:
            _record_submitted(db, application, "gmail", outcome.provider_id)
    elif outcome.outcome == "failed" and not application.submitted_at:
        if outcome.retryable:
            earliest = attempt.finished_at + timedelta(seconds=30 * 2 ** (number - 1))
            retry_at = max(earliest, outcome.retry_after or earliest)
            if number < MAX_ATTEMPTS:
                attempt.retry_at = retry_at
            if outcome.code in {"gmail_http_429", "gmail_http_403"}:
                sender = db.get(GmailConnection, user_id, with_for_update=True, populate_existing=True)
                if sender and sender.subject == sender_subject:
                    sender.rate_limited_until = max(retry_at, as_utc(sender.rate_limited_until)
                                                    if sender.rate_limited_until else retry_at)
        audit(db, application, "submission_failed", outcome.code or "", status=Status.FAILED)
    else:
        audit(db, application, "submission_unconfirmed", outcome.code or "")
    db.commit()
    return application


def confirm_submission(db: Session, application: TrackedApplication, payload: SubmissionConfirmation) -> None:
    draft = _active_draft(db, application, payload.draft_id)
    if application.submitted_at:
        if application.submission_reference != payload.confirmation:
            raise ApplicationConflict("This application already has a recorded submission confirmation.")
        return
    if application.approved_draft_id != draft.id:
        raise ApplicationConflict("Approve this delivery draft before recording submission.")
    if payload.occurred_at and payload.occurred_at > utcnow():
        raise ApplicationConflict("A confirmed submission cannot occur in the future.")
    if draft.channel == "manual" and application.status == Status.APPROVED:
        _record_submitted(db, application, "manual_portal", payload.confirmation, payload.occurred_at)
    elif draft.channel == "gmail" and application.status == Status.ATTEMPTED:
        attempt = latest_attempt(db, application)
        if not attempt or not (attempt.outcome == "unknown" or (
            attempt.outcome == "started" and utcnow() >= as_utc(attempt.started_at) + timedelta(minutes=5)
        )):
            raise ApplicationConflict("Wait for Gmail to return an outcome before recording confirmation.")
        _record_submitted(db, application, "gmail_manual", payload.confirmation, payload.occurred_at)
    else:
        raise ApplicationConflict("This delivery cannot be confirmed through the manual workflow.")
    db.commit()


def update_outcome(db: Session, application: TrackedApplication, payload: OutcomeUpdate) -> None:
    if not application.submitted_at:
        raise ApplicationConflict("Record a confirmed submission before updating the recruitment outcome.")
    if payload.status == Status.INTERVIEW:
        if "interview_at" in payload.model_fields_set:
            application.interview_at = as_utc(payload.interview_at) if payload.interview_at else None
    elif payload.correct_previous and application.status == Status.INTERVIEW:
        application.interview_at = None
    action = "candidate_status_corrected" if payload.correct_previous else "candidate_status_updated"
    audit(db, application, action, payload.note, status=Status(payload.status))
    db.commit()


def record_recruiter_response(db: Session, application: TrackedApplication, note: str) -> None:
    if not application.submitted_at:
        raise ApplicationConflict("Record a confirmed submission before recording a recruiter response.")
    audit(db, application, "recruiter_response", note)
    db.commit()
