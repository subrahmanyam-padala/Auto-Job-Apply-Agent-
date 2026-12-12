from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.app.schemas.jobs import JobMatch, JobRequirements

EvidenceID = Annotated[str, StringConstraints(min_length=1, max_length=80)]
FactKind = Literal["skill", "experience", "project", "education", "certification", "availability", "authorization"]


class PreparationStatus(StrEnum):
    PENDING = "pending"
    BLOCKED = "blocked"
    FAILED = "failed"
    AWAITING_REVIEW = "awaiting_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class FormField(StrEnum):
    NAME = "name"
    EMAIL = "email"
    PHONE = "phone"
    SKILLS = "skills"
    EXPERIENCE = "experience"
    PROJECTS = "projects"
    EDUCATION = "education"
    AVAILABILITY = "availability"
    WORK_AUTHORIZATION = "work_authorization"


class PreparationOptions(BaseModel):
    include_cover_letter: bool = False
    form_fields: list[FormField] = Field(default_factory=list, max_length=9)


class PreparationCreate(PreparationOptions):
    job_id: str = Field(min_length=1, max_length=36)


class JobAnalysis(BaseModel):
    title: str
    company: str
    requirements: JobRequirements
    responsibilities: list[str]
    cover_letter_required: bool


class EvidenceFact(BaseModel):
    id: EvidenceID
    kind: FactKind
    label: str
    context: str = ""
    detail: str = ""
    source_ids: list[str] = Field(default_factory=list)


class CandidateContact(BaseModel):
    name: str | None
    email: str
    phone: str | None


class ResumePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_ids: list[EvidenceID] = Field(default_factory=list, max_length=20)
    experience_ids: list[EvidenceID] = Field(default_factory=list, max_length=8)
    project_ids: list[EvidenceID] = Field(default_factory=list, max_length=8)
    education_ids: list[EvidenceID] = Field(default_factory=list, max_length=6)
    certification_ids: list[EvidenceID] = Field(default_factory=list, max_length=8)
    detail: Literal["concise", "full"] = "full"


class MessagePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    focus_ids: list[EvidenceID] = Field(default_factory=list, max_length=4)
    greeting: Literal["hiring_team", "recruiting_team"] = "hiring_team"


class DraftPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resume: ResumePlan
    message: MessagePlan


class DraftEdit(DraftPlan):
    base_version: int = Field(ge=1)


class ReviewDecision(BaseModel):
    version: int = Field(ge=1)
    decision: Literal["approve", "reject"]
    acknowledge_uncertainty: bool = False


class ResumeSection(BaseModel):
    title: str
    entries: list[EvidenceFact]


class ResumeDocument(BaseModel):
    contact: CandidateContact
    sections: list[ResumeSection]


class ApplicationEmail(BaseModel):
    subject: str
    body: str
    evidence_ids: list[str]


class FormAnswer(BaseModel):
    field: FormField
    answer: str | None
    evidence_ids: list[str] = Field(default_factory=list)


class ApplicationMaterials(BaseModel):
    resume: ResumeDocument
    email: ApplicationEmail
    cover_letter: ApplicationEmail | None
    form_answers: list[FormAnswer]


class VersionRead(BaseModel):
    number: int
    created_at: datetime
    origin: Literal["generated", "edited"]
    reused_standard_resume: bool
    plan: DraftPlan
    materials: ApplicationMaterials

    model_config = ConfigDict(from_attributes=True)


class PreparationEventRead(BaseModel):
    attempt: int
    step: str
    outcome: str
    detail: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PreparationRead(BaseModel):
    id: str
    job_id: str
    status: PreparationStatus
    attempt: int
    options: PreparationOptions
    analysis: JobAnalysis | None
    eligibility: JobMatch | None
    error: str | None
    approved_version: int | None
    latest_version: VersionRead | None
    history: list[PreparationEventRead]


class ResumeComparison(BaseModel):
    from_version: int
    to_version: int
    added_evidence_ids: list[str]
    removed_evidence_ids: list[str]
    reordered_sections: list[str]
    unified_diff: str
