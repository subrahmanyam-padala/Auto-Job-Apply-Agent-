from datetime import date, datetime
from pydantic import BaseModel, Field

from backend.app.models.candidate import (
    EvidenceSourceType,
    ExperienceType,
    SkillVerificationStatus,
)


class SkillCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str | None = Field(default=None, max_length=80)
    verification_status: SkillVerificationStatus = SkillVerificationStatus.UNCONFIRMED
    years_of_experience: int | None = Field(default=None, ge=0, le=60)


class SkillUpdate(BaseModel):
    category: str | None = Field(default=None, max_length=80)
    verification_status: SkillVerificationStatus | None = None
    years_of_experience: int | None = Field(default=None, ge=0, le=60)


class SkillRead(BaseModel):
    id: str
    name: str
    category: str | None
    verification_status: SkillVerificationStatus
    years_of_experience: int | None

    model_config = {"from_attributes": True}


class EducationCreate(BaseModel):
    institution: str = Field(min_length=1, max_length=255)
    degree: str | None = None
    field_of_study: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    gpa: str | None = None
    is_verified: bool = True


class EducationRead(BaseModel):
    id: str
    institution: str
    degree: str | None
    field_of_study: str | None
    start_year: int | None
    end_year: int | None
    gpa: str | None
    is_verified: bool

    model_config = {"from_attributes": True}


class ExperienceCreate(BaseModel):
    company: str = Field(min_length=1, max_length=255)
    role: str = Field(min_length=1, max_length=255)
    experience_type: ExperienceType = ExperienceType.EMPLOYMENT
    location: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    is_current: bool = False
    description: str | None = None
    is_verified: bool = True


class ExperienceRead(BaseModel):
    id: str
    company: str
    role: str
    experience_type: ExperienceType
    location: str | None
    start_date: date | None
    end_date: date | None
    is_current: bool
    description: str | None
    is_verified: bool

    model_config = {"from_attributes": True}


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    technologies: list[str] = Field(default_factory=list)
    url: str | None = None
    is_verified: bool = True


class ProjectRead(BaseModel):
    id: str
    title: str
    description: str | None
    technologies: list[str]
    url: str | None
    is_verified: bool

    model_config = {"from_attributes": True}


class CertificationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    issuer: str | None = None
    issue_year: int | None = None
    credential_url: str | None = None
    is_verified: bool = True


class CertificationRead(BaseModel):
    id: str
    name: str
    issuer: str | None
    issue_year: int | None
    credential_url: str | None
    is_verified: bool

    model_config = {"from_attributes": True}


class CandidateEvidenceRead(BaseModel):
    id: str
    claim_type: str
    claim_text: str
    source_type: EvidenceSourceType
    source_section: str | None
    resume_version_id: str | None
    excerpt: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class JobPreferenceUpdate(BaseModel):
    preferred_roles: list[str] | None = None
    preferred_locations: list[str] | None = None
    remote_only: bool | None = None
    work_authorization: str | None = None
    availability: str | None = None


class JobPreferenceRead(BaseModel):
    preferred_roles: list[str]
    preferred_locations: list[str]
    remote_only: bool
    work_authorization: str | None
    availability: str | None

    model_config = {"from_attributes": True}


class CandidateProfileUpdate(BaseModel):
    full_name: str | None = None
    phone: str | None = None
    location: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    summary: str | None = None
    graduation_year: int | None = None
    availability: str | None = None
    achievements: list[str] | None = None


class CandidateProfileRead(BaseModel):
    id: str
    user_id: str
    full_name: str | None
    phone: str | None
    location: str | None
    linkedin_url: str | None
    github_url: str | None
    portfolio_url: str | None
    summary: str | None
    graduation_year: int | None
    availability: str | None
    achievements: list[str]
    skills: list[SkillRead] = []
    educations: list[EducationRead] = []
    experiences: list[ExperienceRead] = []
    projects: list[ProjectRead] = []
    certifications: list[CertificationRead] = []
    evidences: list[CandidateEvidenceRead] = []
    job_preferences: JobPreferenceRead | None = None

    model_config = {"from_attributes": True}


class ResumeVersionRead(BaseModel):
    id: str
    version_number: int
    file_path: str
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class ResumeRead(BaseModel):
    id: str
    title: str
    original_filename: str
    file_hash: str
    is_primary: bool
    created_at: datetime
    versions: list[ResumeVersionRead] = []

    model_config = {"from_attributes": True}
