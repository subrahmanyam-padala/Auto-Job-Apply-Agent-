from pydantic import BaseModel, Field


class ExtractedContact(BaseModel):
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None


class ExtractedEducation(BaseModel):
    institution: str
    degree: str | None = None
    field_of_study: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    gpa: str | None = None
    evidence_excerpt: str | None = None


class ExtractedSkill(BaseModel):
    name: str
    category: str | None = None
    proficiency_hint: str | None = Field(
        default=None,
        description="Optional hint from resume: 'verified', 'foundational', or 'unconfirmed'",
    )
    evidence_excerpt: str | None = None


class ExtractedExperience(BaseModel):
    company: str
    role: str
    experience_type: str = Field(
        default="employment",
        description="Either 'internship' or 'employment'",
    )
    location: str | None = None
    start_date: str | None = Field(default=None, description="ISO date YYYY-MM-DD if known")
    end_date: str | None = Field(default=None, description="ISO date YYYY-MM-DD if known")
    is_current: bool = False
    description: str | None = None
    evidence_excerpt: str | None = None


class ExtractedProject(BaseModel):
    title: str
    description: str | None = None
    technologies: list[str] = Field(default_factory=list)
    url: str | None = None
    evidence_excerpt: str | None = None


class ExtractedCertification(BaseModel):
    name: str
    issuer: str | None = None
    issue_year: int | None = None
    credential_url: str | None = None
    evidence_excerpt: str | None = None


class ExtractedResumeData(BaseModel):
    contact: ExtractedContact = Field(default_factory=ExtractedContact)
    summary: str | None = None
    graduation_year: int | None = None
    education: list[ExtractedEducation] = Field(default_factory=list)
    skills: list[ExtractedSkill] = Field(default_factory=list)
    internships: list[ExtractedExperience] = Field(default_factory=list)
    employment: list[ExtractedExperience] = Field(default_factory=list)
    projects: list[ExtractedProject] = Field(default_factory=list)
    certifications: list[ExtractedCertification] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    preferred_job_roles: list[str] = Field(default_factory=list)
    preferred_locations: list[str] = Field(default_factory=list)
    availability: str | None = None
