from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy.orm import Session
from typing import Literal

from backend.app.api.deps import get_current_user
from backend.app.db.session import get_db
from backend.app.models.candidate import (
    CandidateEvidence,
    CandidateProfile,
    Certification,
    Education,
    EvidenceSourceType,
    Experience,
    JobPreference,
    Project,
    Skill,
    SkillVerificationStatus,
    User,
)
from backend.app.schemas.candidate import (
    CandidateProfileRead,
    CandidateProfileUpdate,
    CertificationCreate,
    CertificationRead,
    EducationCreate,
    EducationRead,
    ExperienceCreate,
    ExperienceRead,
    JobPreferenceRead,
    JobPreferenceUpdate,
    ProjectCreate,
    ProjectRead,
    SkillCreate,
    SkillRead,
    SkillUpdate,
)
from backend.app.services.job_normalization import normalized

router = APIRouter(prefix="/profile", tags=["profile"])


def _get_or_create_profile(db: Session, user: User) -> CandidateProfile:
    profile = db.query(CandidateProfile).filter(CandidateProfile.user_id == user.id).first()
    if not profile:
        profile = CandidateProfile(user_id=user.id)
        db.add(profile)
        db.flush()
    return profile


@router.get("", response_model=CandidateProfileRead)
def get_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CandidateProfile:
    return _get_or_create_profile(db, current_user)


@router.patch("", response_model=CandidateProfileRead)
def update_profile(
    payload: CandidateProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CandidateProfile:
    profile = _get_or_create_profile(db, current_user)
    values = payload.model_dump(exclude_unset=True)
    for field, value in values.items():
        setattr(profile, field, value)
    if "graduation_year" in values:
        db.query(CandidateEvidence).filter(
            CandidateEvidence.profile_id == profile.id,
            CandidateEvidence.claim_type == "graduation_year",
        ).delete()
        if profile.graduation_year is not None:
            db.add(CandidateEvidence(
                profile_id=profile.id, claim_type="graduation_year",
                claim_text=str(profile.graduation_year),
                source_type=EvidenceSourceType.CANDIDATE_CONFIRMED,
                source_section="profile_review",
            ))
    db.commit()
    db.refresh(profile)
    return profile


@router.put("/preferences", response_model=JobPreferenceRead)
def update_preferences(
    payload: JobPreferenceUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobPreference:
    profile = _get_or_create_profile(db, current_user)
    prefs = profile.job_preferences
    if not prefs:
        prefs = JobPreference(profile_id=profile.id)
        db.add(prefs)
    values = payload.model_dump(exclude_unset=True)
    for field, value in values.items():
        setattr(prefs, field, value)
    if "availability" in values:
        db.query(CandidateEvidence).filter_by(profile_id=profile.id, claim_type="availability").delete()
        if prefs.availability and normalized(prefs.availability):
            db.add(CandidateEvidence(
                profile_id=profile.id, claim_type="availability", claim_text=prefs.availability,
                source_type=EvidenceSourceType.CANDIDATE_CONFIRMED, source_section="job_preferences",
            ))
    db.commit()
    db.refresh(prefs)
    return prefs


@router.post("/skills", response_model=SkillRead, status_code=status.HTTP_201_CREATED)
def add_skill(
    payload: SkillCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Skill:
    profile = _get_or_create_profile(db, current_user)
    existing = (
        db.query(Skill)
        .filter(Skill.profile_id == profile.id, Skill.name.ilike(payload.name))
        .first()
    )
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Skill already exists.")
    skill = Skill(profile_id=profile.id, **payload.model_dump())
    db.add(skill)
    db.add(
        CandidateEvidence(
            profile_id=profile.id,
            claim_type="skill",
            claim_text=payload.name,
            source_type=EvidenceSourceType.CANDIDATE_CONFIRMED,
            source_section="manual_entry",
        )
    )
    db.commit()
    db.refresh(skill)
    return skill


@router.patch("/skills/{skill_id}", response_model=SkillRead)
def update_skill(
    skill_id: str,
    payload: SkillUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Skill:
    profile = _get_or_create_profile(db, current_user)
    skill = db.query(Skill).filter(Skill.id == skill_id, Skill.profile_id == profile.id).first()
    if not skill:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill not found.")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(skill, field, value)
    if payload.verification_status == SkillVerificationStatus.VERIFIED:
        confirmation = db.query(CandidateEvidence).filter_by(
            profile_id=profile.id, claim_type="skill", claim_text=skill.name,
            source_type=EvidenceSourceType.CANDIDATE_CONFIRMED,
        ).first()
        if confirmation is None:
            db.add(CandidateEvidence(
                profile_id=profile.id, claim_type="skill", claim_text=skill.name,
                source_type=EvidenceSourceType.CANDIDATE_CONFIRMED, source_section="profile_review",
            ))
    db.commit()
    db.refresh(skill)
    return skill


@router.delete("/skills/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_skill(
    skill_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    profile = _get_or_create_profile(db, current_user)
    skill = db.query(Skill).filter(Skill.id == skill_id, Skill.profile_id == profile.id).first()
    if not skill:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill not found.")
    db.delete(skill)
    db.commit()


@router.post("/education", response_model=EducationRead, status_code=status.HTTP_201_CREATED)
def add_education(
    payload: EducationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Education:
    profile = _get_or_create_profile(db, current_user)
    edu = Education(profile_id=profile.id, **payload.model_dump())
    db.add(edu)
    db.commit()
    db.refresh(edu)
    return edu


@router.delete("/education/{edu_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_education(
    edu_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    profile = _get_or_create_profile(db, current_user)
    edu = db.query(Education).filter(Education.id == edu_id, Education.profile_id == profile.id).first()
    if not edu:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Education not found.")
    db.delete(edu)
    db.commit()


@router.post("/experience", response_model=ExperienceRead, status_code=status.HTTP_201_CREATED)
def add_experience(
    payload: ExperienceCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Experience:
    profile = _get_or_create_profile(db, current_user)
    exp = Experience(profile_id=profile.id, **payload.model_dump())
    db.add(exp)
    db.commit()
    db.refresh(exp)
    return exp


@router.delete("/experience/{exp_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_experience(
    exp_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    profile = _get_or_create_profile(db, current_user)
    exp = db.query(Experience).filter(Experience.id == exp_id, Experience.profile_id == profile.id).first()
    if not exp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Experience not found.")
    db.delete(exp)
    db.commit()


@router.post("/projects", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def add_project(
    payload: ProjectCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Project:
    profile = _get_or_create_profile(db, current_user)
    proj = Project(profile_id=profile.id, **payload.model_dump())
    db.add(proj)
    db.commit()
    db.refresh(proj)
    return proj


@router.delete("/projects/{proj_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    proj_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    profile = _get_or_create_profile(db, current_user)
    proj = db.query(Project).filter(Project.id == proj_id, Project.profile_id == profile.id).first()
    if not proj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    db.delete(proj)
    db.commit()


@router.post("/certifications", response_model=CertificationRead, status_code=status.HTTP_201_CREATED)
def add_certification(
    payload: CertificationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Certification:
    profile = _get_or_create_profile(db, current_user)
    cert = Certification(profile_id=profile.id, **payload.model_dump())
    db.add(cert)
    db.commit()
    db.refresh(cert)
    return cert


@router.delete("/certifications/{cert_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_certification(
    cert_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    profile = _get_or_create_profile(db, current_user)
    cert = (
        db.query(Certification)
        .filter(Certification.id == cert_id, Certification.profile_id == profile.id)
        .first()
    )
    if not cert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certification not found.")
    db.delete(cert)
    db.commit()


@router.patch("/records/{kind}/{record_id}", response_model=EducationRead | ExperienceRead | ProjectRead | CertificationRead)
def edit_record(
    kind: Literal["education", "experience", "projects", "certifications"], record_id: str, payload: dict,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    model, schema = {
        "education": (Education, EducationCreate), "experience": (Experience, ExperienceCreate),
        "projects": (Project, ProjectCreate), "certifications": (Certification, CertificationCreate),
    }[kind]
    profile = _get_or_create_profile(db, current_user)
    record = db.query(model).filter(model.profile_id == profile.id, model.id == record_id).first()
    if record is None:
        raise HTTPException(404, "Profile record not found.")
    try:
        values = {key: getattr(record, key) for key in schema.model_fields}
        validated = schema.model_validate(values | payload)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_context=False, include_input=False)) from exc
    for key, value in validated.model_dump().items():
        setattr(record, key, value)
    if kind in {"experience", "projects"} and set(payload) - {"is_verified"}:
        record.embedding = None
    db.commit()
    db.refresh(record)
    return record
