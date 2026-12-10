from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, HttpUrl, StringConstraints, model_validator

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
SkillName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
BoardToken = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]
Degree = Literal["high_school", "associate", "bachelor", "master", "doctorate"]
Workplace = Literal["remote", "hybrid", "on_site"]


def _no_url_credentials(url: HttpUrl) -> HttpUrl:
    if url.username or url.password:
        raise ValueError("Posting links must not include credentials.")
    return url


PostingURL = Annotated[HttpUrl, AfterValidator(_no_url_credentials)]


class JobBoard(BaseModel):
    provider: Literal["greenhouse", "lever", "lever_eu"]
    token: BoardToken
    company: ShortText

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.token}"


class JobRequirements(BaseModel):
    minimum_degree: Degree | None = None
    fields_of_study: list[ShortText] = Field(default_factory=list, max_length=25)
    graduation_year_min: int | None = Field(default=None, ge=1900, le=2200)
    graduation_year_max: int | None = Field(default=None, ge=1900, le=2200)
    minimum_experience_years: float | None = Field(default=None, ge=0, le=60)
    experience_scope: Literal["employment", "including_internships"] = "employment"
    required_skills: list[SkillName] = Field(default_factory=list, max_length=100)
    preferred_skills: list[SkillName] = Field(default_factory=list, max_length=100)
    work_authorization: ShortText | None = None
    review_required: bool = False

    @model_validator(mode="after")
    def validate_graduation_range(self) -> "JobRequirements":
        if (
            self.graduation_year_min is not None
            and self.graduation_year_max is not None
            and self.graduation_year_min > self.graduation_year_max
        ):
            raise ValueError("The graduation year range is inverted.")
        return self


class JobContent(BaseModel):
    company: ShortText
    title: ShortText
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60000)]
    location: ShortText | None = None
    workplace: Workplace | None = None
    employment_type: ShortText | None = None
    posted_on: date | None = None
    expires_on: date | None = None
    application_url: PostingURL | None = None
    application_method: Literal["portal", "email", "unknown"] = "unknown"


class ManualJob(JobContent):
    source_url: PostingURL | None = None
    requirements: JobRequirements | None = None


class JobURL(BaseModel):
    url: PostingURL


class Eligibility(StrEnum):
    ELIGIBLE = "eligible"
    UNCERTAIN = "uncertain"
    INELIGIBLE = "ineligible"


class RequirementCheck(BaseModel):
    criterion: str
    status: Literal["met", "unmet", "unknown"]
    requirement: str
    candidate_evidence: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class JobMatch(BaseModel):
    eligibility: Eligibility
    checks: list[RequirementCheck]
    matched_required_skills: list[str]
    matched_preferred_skills: list[str]
    missing_mandatory_skills: list[str]
    unconfirmed_mandatory_skills: list[str]
    missing_preferred_skills: list[str]
    semantic_similarity: float | None = None
    relevance: float | None = None


class JobOriginRead(BaseModel):
    board: str
    source_url: str
    discovered_at: datetime
    last_seen_at: datetime
    is_available: bool

    model_config = {"from_attributes": True}


class JobRead(JobContent):
    id: str
    source_url: str | None
    origins: list[JobOriginRead]
    discovered_at: datetime
    availability: Literal["active", "unavailable", "expired", "unknown"]
    requirements: JobRequirements
    match: JobMatch


class JobPage(BaseModel):
    items: list[JobRead]
    total: int
