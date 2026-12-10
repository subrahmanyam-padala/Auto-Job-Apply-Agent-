import re
from collections import defaultdict
from datetime import date, timedelta

from backend.app.models.candidate import (
    CandidateProfile, EvidenceSourceType, Experience, ExperienceType, SkillVerificationStatus,
)
from backend.app.models.jobs import Job
from backend.app.schemas.jobs import Eligibility, JobMatch, JobRequirements, RequirementCheck
from backend.app.services.job_normalization import degree_level, normalized, skill_key

DEGREES = ("high_school", "associate", "bachelor", "master", "doctorate")
JURISDICTIONS = {
    "united states": "us", "usa": "us", "u.s.": "us", "u.s.a.": "us",
    "united kingdom": "gb", "uk": "gb", "india": "in", "canada": "ca",
    "australia": "au", "germany": "de", "european union": "eu",
}


class CandidateQualifications:
    def __init__(self, profile: CandidateProfile | None) -> None:
        self.profile = profile
        self.confirmations: dict[tuple[str, str], list[str]] = defaultdict(list)
        self.skill_evidence: dict[str, list[str]] = defaultdict(list)
        if profile is None:
            self.skills = {}
            self.verified_skills = {}
            return
        for evidence in profile.evidences:
            if evidence.source_type == EvidenceSourceType.CANDIDATE_CONFIRMED:
                self.confirmations[evidence.claim_type, normalized(evidence.claim_text)].append(evidence.id)
            if evidence.claim_type == "skill" and (
                evidence.source_type == EvidenceSourceType.CANDIDATE_CONFIRMED or evidence.resume_version_id
            ):
                self.skill_evidence[skill_key(evidence.claim_text)].append(evidence.id)
        self.skills = {skill_key(skill.name): skill.name for skill in profile.skills}
        self.verified_skills = {
            skill_key(skill.name): skill.name for skill in profile.skills
            if skill.verification_status == SkillVerificationStatus.VERIFIED
            and self.confirmations.get(("skill", normalized(skill.name)))
        }


def _education_check(candidate: CandidateQualifications, req: JobRequirements) -> RequirementCheck:
    profile = candidate.profile
    programs = (profile.educations if profile else [])
    accepted_fields = {normalized(field) for field in req.fields_of_study}
    minimum = DEGREES.index(req.minimum_degree) if req.minimum_degree else 0
    verified = []
    pending = False
    for program in programs:
        level = degree_level(program.degree or "")
        field = normalized(program.field_of_study or "")
        if not program.is_verified or (req.minimum_degree and level is None) or (accepted_fields and not field):
            pending = True
            continue
        if not req.minimum_degree or DEGREES.index(level) >= minimum:
            if not accepted_fields or field in accepted_fields:
                return RequirementCheck(
                    criterion="education", status="met", requirement=_education_label(req),
                    candidate_evidence=[_program_label(program)],
                )
        verified.append(_program_label(program))
    return RequirementCheck(
        criterion="education", status="unmet" if verified and not pending else "unknown",
        requirement=_education_label(req), candidate_evidence=verified,
    )


def _education_label(req: JobRequirements) -> str:
    label = req.minimum_degree.replace("_", " ").capitalize() + " degree or higher" if req.minimum_degree else "Education"
    return label + (" in " + " or ".join(req.fields_of_study) if req.fields_of_study else "")


def _program_label(program) -> str:
    qualifications = ", ".join(filter(None, [program.degree, program.field_of_study]))
    return f"{qualifications} at {program.institution}" if qualifications else program.institution


def _graduation_check(candidate: CandidateQualifications, req: JobRequirements) -> RequirementCheck:
    profile = candidate.profile
    years: list[int] = []
    evidence_ids = []
    if profile:
        evidence_ids = candidate.confirmations.get(("graduation_year", str(profile.graduation_year)), [])
        if evidence_ids:
            years = [profile.graduation_year]
        else:
            years = sorted({item.end_year for item in profile.educations if item.is_verified and item.end_year})
    minimum = req.graduation_year_min or 0
    maximum = req.graduation_year_max or 9999
    label = (f"{minimum}–{maximum}" if minimum and maximum != 9999
             else f"{minimum} or later" if minimum else f"{maximum} or earlier")
    outcomes = [minimum <= year <= maximum for year in years]
    status = "unknown"
    if outcomes and all(outcomes):
        status = "met"
    if outcomes and not any(outcomes):
        status = "unmet"
    return RequirementCheck(
        criterion="graduation_year", status=status, requirement=f"Graduation year {label}",
        candidate_evidence=[str(year) for year in years], evidence_ids=evidence_ids,
    )


def _employment_evidence(item: Experience) -> str:
    return f"{item.role} at {item.company} ({item.experience_type.value})"


def _experience_check(candidate: CandidateQualifications, req: JobRequirements, today: date) -> RequirementCheck:
    profile = candidate.profile
    periods = []
    evidence = []
    pending = False
    for item in profile.experiences if profile else []:
        if req.experience_scope == "employment" and item.experience_type != ExperienceType.EMPLOYMENT:
            continue
        end = min(item.end_date or today, today) if item.end_date or item.is_current else None
        if not item.is_verified or item.start_date is None or end is None or item.start_date > end:
            pending = True
            continue
        periods.append((item.start_date, end))
        evidence.append(f"{_employment_evidence(item)}, {item.start_date} to {end}")
    total_days = 0
    covered_until = date.min
    for start, end in sorted(periods):
        if end > covered_until:
            total_days += max(0, (end - max(start, covered_until + timedelta(days=1))).days + 1)
            covered_until = end
    years = req.minimum_experience_years
    if total_days >= int(years * 365.25):
        status = "met"
    elif periods and not pending:
        status = "unmet"
    else:
        status = "unknown"
    scope = "including internships" if req.experience_scope == "including_internships" else "employment"
    return RequirementCheck(
        criterion="experience", status=status, requirement=f"At least {years:g} years of experience ({scope})",
        candidate_evidence=evidence,
    )


def _location_checks(candidate: CandidateQualifications, job: Job) -> list[RequirementCheck]:
    profile = candidate.profile
    preferences = profile.job_preferences if profile else None
    if not preferences:
        return []
    evidence = [part for part in [job.location, job.workplace] if part]
    if preferences.remote_only:
        return [RequirementCheck(
            criterion="location", requirement="Candidate prefers remote-only work",
            status=("met" if job.workplace == "remote" else "unmet" if job.workplace else "unknown"),
            candidate_evidence=evidence,
        )]
    locations = [location.strip() for location in preferences.preferred_locations or [] if location.strip()]
    if not locations:
        return []
    is_remote = job.workplace == "remote" and any(normalized(city) == "remote" for city in locations)
    matching = job.location and any(
        normalized(city) != "remote" and re.search(
            rf"(?<!\w){re.escape(normalized(city))}(?!\w)", normalized(job.location)
        )
        for city in locations
    )
    status = "met" if is_remote or matching else "unmet" if job.location else "unknown"
    return [RequirementCheck(
        criterion="location", requirement="Candidate prefers " + " or ".join(locations),
        status=status, candidate_evidence=evidence,
    )]


def _authorization_check(candidate: CandidateQualifications, requirement: str) -> RequirementCheck:
    profile = candidate.profile
    preferences = profile.job_preferences if profile else None
    authorization = preferences.work_authorization if preferences else None
    target = JURISDICTIONS.get(normalized(requirement), normalized(requirement))
    status = "unknown"
    for entry in re.split(r"[,;]", authorization or ""):
        text = normalized(entry)
        denied = text.startswith("not authorized in ")
        text = text.removeprefix("not authorized in ").removeprefix("authorized to work in ").removeprefix("authorized in ")
        if text and JURISDICTIONS.get(text, text) == target:
            if status == "met" and denied or status == "unmet" and not denied:
                status = "unknown"
                break
            status = "unmet" if denied else "met"
    return RequirementCheck(
        criterion="work_authorization", status=status, requirement=f"Work authorization in {requirement}",
        candidate_evidence=[authorization] if authorization else [],
    )


def evaluate_eligibility(
    candidate: CandidateQualifications, job: Job, req: JobRequirements, today: date, state: str,
) -> JobMatch:
    checks = []
    matched_required = []
    missing_required = []
    unconfirmed = []
    matched_preferred = []
    missing_preferred = []
    if state in {"unavailable", "expired"}:
        checks.append(RequirementCheck(criterion="availability", status="unmet", requirement=f"Posting is {state}"))
    if req.minimum_degree or req.fields_of_study:
        checks.append(_education_check(candidate, req))
    if req.graduation_year_min or req.graduation_year_max:
        checks.append(_graduation_check(candidate, req))
    if req.minimum_experience_years is not None:
        checks.append(_experience_check(candidate, req, today))
    checks.extend(_location_checks(candidate, job))
    if req.work_authorization:
        checks.append(_authorization_check(candidate, req.work_authorization))

    for key, name in {skill_key(name): name for name in req.required_skills}.items():
        if key in candidate.verified_skills:
            matched_required.append(name)
            status = "met"
        elif key in candidate.skills:
            unconfirmed.append(name)
            status = "unknown"
        else:
            missing_required.append(name)
            status = "unmet" if candidate.skills else "unknown"
        checks.append(RequirementCheck(
            criterion="mandatory_skill", status=status, requirement=name,
            candidate_evidence=[candidate.skills[key]] if key in candidate.skills else [],
            evidence_ids=candidate.skill_evidence.get(key, []) if key in candidate.skills else [],
        ))
    for key, name in {skill_key(name): name for name in req.preferred_skills}.items():
        if key in candidate.verified_skills:
            matched_preferred.append(name)
            checks.append(RequirementCheck(
                criterion="preferred_skill", status="met", requirement=name,
                candidate_evidence=[candidate.verified_skills[key]], evidence_ids=candidate.skill_evidence[key],
            ))
        else:
            missing_preferred.append(name)
    if req.review_required:
        checks.append(RequirementCheck(
            criterion="requirements_review", status="unknown", requirement="Review the full job description for additional requirements",
        ))
    statuses = {check.status for check in checks}
    eligibility = Eligibility.ELIGIBLE
    if "unmet" in statuses:
        eligibility = Eligibility.INELIGIBLE
    elif "unknown" in statuses:
        eligibility = Eligibility.UNCERTAIN
    return JobMatch(
        eligibility=eligibility, checks=checks, matched_required_skills=matched_required,
        missing_mandatory_skills=missing_required, unconfirmed_mandatory_skills=unconfirmed,
        matched_preferred_skills=matched_preferred, missing_preferred_skills=missing_preferred,
    )
