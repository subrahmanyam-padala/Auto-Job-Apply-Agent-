from datetime import date
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.candidate import (
    CandidateEvidence,
    CandidateProfile,
    Certification,
    Education,
    EvidenceSourceType,
    Experience,
    ExperienceType,
    JobPreference,
    Project,
    Resume,
    ResumeVersion,
    Skill,
    SkillVerificationStatus,
    User,
)
from backend.app.schemas.extraction import ExtractedResumeData
from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.llm_extractor import ResumeExtractor
from backend.app.services.pdf_parser import compute_file_hash, extract_text_from_pdf


class DuplicateResumeError(Exception):
    """Raised when the exact same PDF has already been uploaded by this user."""


def _parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _map_skill_status(hint: str | None) -> SkillVerificationStatus:
    if hint == SkillVerificationStatus.VERIFIED.value:
        return SkillVerificationStatus.VERIFIED
    if hint == SkillVerificationStatus.FOUNDATIONAL.value:
        return SkillVerificationStatus.FOUNDATIONAL
    return SkillVerificationStatus.UNCONFIRMED


def ingest_resume(
    db: Session,
    user_id: str,
    filename: str,
    file_bytes: bytes,
    extractor: ResumeExtractor,
    embedder: EmbeddingService | None,
    title: str | None = None,
    resume_id: str | None = None,
) -> tuple[Resume, ResumeVersion, ExtractedResumeData]:
    """Parse, extract, deduplicate, store evidence, and embed a candidate resume."""
    file_hash = compute_file_hash(file_bytes)
    db.execute(select(User.id).where(User.id == user_id).with_for_update())
    original = db.scalar(select(Resume.id).where(Resume.user_id == user_id, Resume.file_hash == file_hash).limit(1))
    version_id = db.scalar(select(ResumeVersion.id).join(Resume).where(
        Resume.user_id == user_id, ResumeVersion.file_hash == file_hash,
    ).limit(1))
    if original or version_id:
        raise DuplicateResumeError("This exact resume file has already been uploaded.")

    extracted_text = extract_text_from_pdf(file_bytes)
    structured: ExtractedResumeData = extractor.extract(extracted_text)

    if resume_id:
        resume = db.query(Resume).filter(Resume.id == resume_id, Resume.user_id == user_id).first()
        if not resume:
            raise ValueError("Target resume not found.")
        next_version = max((item.version_number for item in resume.versions), default=0) + 1
    else:
        has_any = db.query(Resume).filter(Resume.user_id == user_id).count() > 0
        resume = Resume(
            user_id=user_id,
            title=title or filename,
            original_filename=filename,
            file_hash=file_hash,
            is_primary=not has_any,
        )
        db.add(resume)
        db.flush()
        next_version = 1

    for prev in resume.versions:
        prev.is_active = False

    version = ResumeVersion(
        resume_id=resume.id,
        version_number=next_version,
        file_path="",
        pdf_content=file_bytes,
        file_hash=file_hash,
        extracted_text=extracted_text,
        structured_data=structured.model_dump(mode="json"),
        is_active=True,
    )
    db.add(version)
    db.flush()

    profile = db.query(CandidateProfile).filter(CandidateProfile.user_id == user_id).first()
    if not profile:
        profile = CandidateProfile(user_id=user_id)
        db.add(profile)
        db.flush()

    # Populate missing contact/profile fields without overwriting candidate edits
    contact = structured.contact
    if not profile.full_name and contact.full_name:
        profile.full_name = contact.full_name
    if not profile.phone and contact.phone:
        profile.phone = contact.phone
    if not profile.location and contact.location:
        profile.location = contact.location
    if not profile.linkedin_url and contact.linkedin_url:
        profile.linkedin_url = contact.linkedin_url
    if not profile.github_url and contact.github_url:
        profile.github_url = contact.github_url
    if not profile.portfolio_url and contact.portfolio_url:
        profile.portfolio_url = contact.portfolio_url
    if not profile.summary and structured.summary:
        profile.summary = structured.summary
    if not profile.graduation_year and structured.graduation_year:
        profile.graduation_year = structured.graduation_year
    if not profile.availability and structured.availability:
        profile.availability = structured.availability
    if structured.achievements:
        existing_ach = set(profile.achievements or [])
        for ach in structured.achievements:
            if ach not in existing_ach:
                profile.achievements = [*(profile.achievements or []), ach]
                existing_ach.add(ach)

    # Skills (deduplicated per profile)
    existing_skills = {s.name.lower(): s for s in profile.skills}
    for sk in structured.skills:
        if sk.name.lower() not in existing_skills:
            skill_obj = Skill(
                profile_id=profile.id,
                name=sk.name,
                category=sk.category,
                verification_status=_map_skill_status(sk.proficiency_hint),
            )
            db.add(skill_obj)
            existing_skills[sk.name.lower()] = skill_obj
            db.add(
                CandidateEvidence(
                    profile_id=profile.id,
                    claim_type="skill",
                    claim_text=sk.name,
                    source_type=EvidenceSourceType.RESUME_SECTION,
                    source_section="skills",
                    resume_version_id=version.id,
                    excerpt=sk.evidence_excerpt,
                )
            )

    # Education
    for edu in structured.education:
        db.add(
            Education(
                profile_id=profile.id,
                institution=edu.institution,
                degree=edu.degree,
                field_of_study=edu.field_of_study,
                start_year=edu.start_year,
                end_year=edu.end_year,
                gpa=edu.gpa,
                is_verified=False,
            )
        )
        db.add(
            CandidateEvidence(
                profile_id=profile.id,
                claim_type="education",
                claim_text=f"{edu.degree or ''} {edu.field_of_study or ''} at {edu.institution}".strip(),
                source_type=EvidenceSourceType.RESUME_SECTION,
                source_section="education",
                resume_version_id=version.id,
                excerpt=edu.evidence_excerpt,
            )
        )

    # Internships & Employment
    for exp_item, exp_type in [
        *[(i, ExperienceType.INTERNSHIP) for i in structured.internships],
        *[(e, ExperienceType.EMPLOYMENT) for e in structured.employment],
    ]:
        exp_text = f"{exp_item.role} at {exp_item.company}. {exp_item.description or ''}".strip()
        db.add(
            Experience(
                profile_id=profile.id,
                company=exp_item.company,
                role=exp_item.role,
                experience_type=exp_type,
                location=exp_item.location,
                start_date=_parse_iso_date(exp_item.start_date),
                end_date=_parse_iso_date(exp_item.end_date),
                is_current=exp_item.is_current,
                description=exp_item.description,
                embedding=embedder.embed_text(exp_text) if embedder else None,
                is_verified=False,
            )
        )
        db.add(
            CandidateEvidence(
                profile_id=profile.id,
                claim_type=exp_type.value,
                claim_text=f"{exp_item.role} at {exp_item.company}",
                source_type=EvidenceSourceType.RESUME_SECTION,
                source_section=exp_type.value,
                resume_version_id=version.id,
                excerpt=exp_item.evidence_excerpt,
            )
        )

    # Projects
    for proj in structured.projects:
        proj_text = f"{proj.title}. {proj.description or ''} Technologies: {', '.join(proj.technologies)}".strip()
        db.add(
            Project(
                profile_id=profile.id,
                title=proj.title,
                description=proj.description,
                technologies=proj.technologies,
                url=proj.url,
                embedding=embedder.embed_text(proj_text) if embedder else None,
                is_verified=False,
            )
        )
        db.add(
            CandidateEvidence(
                profile_id=profile.id,
                claim_type="project",
                claim_text=proj.title,
                source_type=EvidenceSourceType.RESUME_SECTION,
                source_section="projects",
                resume_version_id=version.id,
                excerpt=proj.evidence_excerpt,
            )
        )

    # Certifications
    for cert in structured.certifications:
        db.add(
            Certification(
                profile_id=profile.id,
                name=cert.name,
                issuer=cert.issuer,
                issue_year=cert.issue_year,
                credential_url=cert.credential_url,
                is_verified=False,
            )
        )

    # Job Preferences
    if structured.preferred_job_roles or structured.preferred_locations or structured.availability:
        prefs = profile.job_preferences
        if not prefs:
            prefs = JobPreference(profile_id=profile.id)
            db.add(prefs)
        if not prefs.preferred_roles and structured.preferred_job_roles:
            prefs.preferred_roles = structured.preferred_job_roles
        if not prefs.preferred_locations and structured.preferred_locations:
            prefs.preferred_locations = structured.preferred_locations
        if not prefs.availability and structured.availability:
            prefs.availability = structured.availability

    # Profile-level embedding
    profile_summary_text = "\n".join(
        filter(
            None,
            [
                profile.summary,
                "Skills: " + ", ".join(s.name for s in structured.skills) if structured.skills else None,
            ],
        )
    )
    if profile_summary_text and embedder:
        profile.profile_embedding = embedder.embed_text(profile_summary_text)

    db.commit()
    db.refresh(resume)
    db.refresh(version)
    return resume, version, structured
