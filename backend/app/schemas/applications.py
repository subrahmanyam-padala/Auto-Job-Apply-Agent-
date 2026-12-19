from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, EmailStr, StringConstraints, model_validator

from backend.app.schemas.preparations import FormAnswer

ID = Annotated[str, StringConstraints(min_length=1, max_length=36)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
GrantCode = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{40,100}$")]


class ApplicationStatus(StrEnum):
    DISCOVERED = "discovered"
    ELIGIBLE = "eligible"
    SHORTLISTED = "shortlisted_by_candidate"
    PREPARED = "application_prepared"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    ATTEMPTED = "submission_attempted"
    SUBMITTED = "submitted"
    FAILED = "submission_failed"
    ASSESSMENT = "assessment_received"
    INTERVIEW = "interview_scheduled"
    REJECTED = "rejected"
    OFFER = "offer_received"


class ApplicationCreate(BaseModel):
    job_id: ID


class ApprovedPreparationRead(BaseModel):
    id: str
    job_title: str
    approved_version: int


class DeliveryCreate(BaseModel):
    preparation_id: ID
    channel: Literal["gmail", "manual"]
    recipient: EmailStr | None = None

    @model_validator(mode="after")
    def validate_recipient(self) -> "DeliveryCreate":
        if (self.channel == "gmail") != (self.recipient is not None):
            raise ValueError("Provide one recipient for a Gmail draft.")
        return self


class DraftSelection(BaseModel):
    draft_id: ID


class SubmissionConfirmation(DraftSelection):
    confirmation: Note
    occurred_at: AwareDatetime | None = None


class OutcomeUpdate(BaseModel):
    status: Literal["submitted", "assessment_received", "interview_scheduled", "rejected", "offer_received"]
    note: Note
    interview_at: AwareDatetime | None = None
    correct_previous: bool = False

    @model_validator(mode="after")
    def validate_interview(self) -> "OutcomeUpdate":
        if self.interview_at and self.status != "interview_scheduled":
            raise ValueError("Only an interview outcome can specify an interview time.")
        return self


class AttachmentRead(BaseModel):
    filename: str
    content_type: str
    sha256: str
    size: int


class DeliveryRead(BaseModel):
    id: str
    preparation_id: str
    resume_version: int
    channel: Literal["gmail", "manual"]
    sender: str | None = None
    recipient: str | None = None
    subject: str | None = None
    body: str | None = None
    cover_letter: str | None = None
    form_answers: list[FormAnswer]
    application_url: str | None = None
    attachment: AttachmentRead
    cover_letter_attachment: AttachmentRead | None = None
    created_at: datetime


class AttemptRead(BaseModel):
    draft_id: str
    number: int
    outcome: str
    error_code: str | None
    retry_at: datetime | None
    message_id: str
    provider_message_id: str | None
    started_at: datetime
    finished_at: datetime | None

    model_config = {"from_attributes": True}


class AuditRead(BaseModel):
    action: str
    before: ApplicationStatus | None
    after: ApplicationStatus
    detail: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ApplicationRead(BaseModel):
    id: str
    job_id: str
    job_title: str | None = None
    company: str | None = None
    status: ApplicationStatus
    draft: DeliveryRead | None
    approved_draft_id: str | None
    submitted_at: datetime | None
    submission_source: str | None
    submission_reference: str | None
    interview_at: datetime | None = None
    latest_attempt: AttemptRead | None
    created_at: datetime


class GmailConnectionRead(BaseModel):
    email: str | None


class GmailConnectRead(BaseModel):
    authorization_url: str


class GmailGrantRead(BaseModel):
    email: str
    connection_code: str


class GmailConfirm(BaseModel):
    connection_code: GrantCode
    email: EmailStr


class ReminderCreate(BaseModel):
    remind_at: AwareDatetime
    note: Note


class ReminderRead(BaseModel):
    id: str
    application_id: str
    remind_at: datetime
    note: str
    status: Literal["scheduled", "due", "dismissed"]

    model_config = {"from_attributes": True}
