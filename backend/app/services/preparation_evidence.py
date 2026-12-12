import re
from collections.abc import Iterable

from backend.app.models.candidate import User
from backend.app.models.jobs import Job
from backend.app.schemas.jobs import JobRequirements
from backend.app.schemas.preparations import CandidateContact, EvidenceFact, JobAnalysis
from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.job_eligibility import CandidateQualifications
from backend.app.services.job_matching import _cosine, _embed
from backend.app.services.job_normalization import normalized, plain_description, skill_key


def analyze_job(job: Job) -> JobAnalysis:
    description = plain_description(job.description)
    responsibilities = []
    in_section = False
    headings = {"responsibilities", "key responsibilities", "what you'll do", "what you will do", "your role"}
    for line in description.splitlines():
        title, separator, detail = line.partition(":")
        if normalized(title).replace("’", "'") in headings:
            in_section = True
            line = detail.strip()
        elif in_section and (normalized(title) in {
            "qualifications", "requirements", "preferred qualifications", "minimum qualifications", "benefits",
            "about us", "about you", "how to apply",
        } or (separator and not detail)):
            in_section = False
        if in_section and line and len(line) <= 400:
            responsibilities.append(line)
    cover_letter_required = any(
        re.fullmatch(
            r"(?:a )?cover letter (?:is )?(?:required|mandatory)[.!]?", line.strip(" \t•-*"), re.I,
        ) or re.fullmatch(r"(?:please )?include (?:a|your) cover letter[.!]?", line.strip(" \t•-*"), re.I)
        for line in description.splitlines()
    )
    return JobAnalysis(
        title=job.title, company=job.company, requirements=JobRequirements.model_validate(job.requirements),
        responsibilities=list(dict.fromkeys(responsibilities))[:12], cover_letter_required=cover_letter_required,
    )


def _joined(parts: Iterable[str | None], separator: str = " | ") -> str:
    return separator.join(part.strip() for part in parts if part and part.strip())


def _dates(start, end, current: bool = False) -> str:
    if start and (end or current):
        return f"{start} to {end or 'Present'}"
    return str(start or end or "")


def collect_evidence(user: User) -> tuple[CandidateContact, list[EvidenceFact]]:
    profile = user.profile
    contact = CandidateContact(
        name=profile.full_name if profile else None, email=user.email, phone=profile.phone if profile else None,
    )
    if profile is None:
        return contact, []

    qualifications = CandidateQualifications(profile)
    facts = [
        EvidenceFact(
            id=f"skill:{skill.id}", kind="skill", label=skill.name,
            source_ids=sorted(qualifications.confirmations["skill", normalized(skill.name)]),
        )
        for skill in profile.skills if qualifications.verified_skills.get(skill_key(skill.name)) == skill.name
    ]
    facts.extend(EvidenceFact(
        id=f"experience:{item.id}", kind="experience", label=item.role,
        context=_joined([item.company, _dates(item.start_date, item.end_date, item.is_current), item.experience_type.value]),
        detail=item.description or "", source_ids=[item.id],
    ) for item in profile.experiences if item.is_verified)
    facts.extend(EvidenceFact(
        id=f"project:{item.id}", kind="project", label=item.title,
        context=_joined(dict.fromkeys(item.technologies), ", "), detail=item.description or "", source_ids=[item.id],
    ) for item in profile.projects if item.is_verified)
    facts.extend(EvidenceFact(
        id=f"education:{item.id}", kind="education", label=_joined([item.degree, item.field_of_study], " in ") or item.institution,
        context=_joined([item.institution if item.degree or item.field_of_study else None,
                         _dates(item.start_year, item.end_year)]), source_ids=[item.id],
    ) for item in profile.educations if item.is_verified)
    facts.extend(EvidenceFact(
        id=f"certification:{item.id}", kind="certification", label=item.name,
        context=_joined([item.issuer, str(item.issue_year) if item.issue_year else None]), source_ids=[item.id],
    ) for item in profile.certifications if item.is_verified)
    preferences = profile.job_preferences
    if preferences:
        if preferences.availability and (
            sources := qualifications.confirmations.get(("availability", normalized(preferences.availability)))
        ):
            facts.append(EvidenceFact(
                id=f"availability:{preferences.id}", kind="availability",
                label=preferences.availability, source_ids=sorted(sources),
            ))
        if preferences.work_authorization:
            facts.append(EvidenceFact(
                id=f"authorization:{preferences.id}", kind="authorization",
                label=preferences.work_authorization, source_ids=[preferences.id],
            ))
    return contact, sorted(facts, key=lambda item: (item.kind, item.label.casefold(), item.id))


def rank_evidence(
    analysis: JobAnalysis, facts: list[EvidenceFact], embedder: EmbeddingService | None,
) -> list[EvidenceFact]:
    terms = {
        term for term in re.findall(r"[\w+#.]+", normalized(" ".join([analysis.title, *analysis.responsibilities])))
        if len(term) > 2 and term not in {"the", "and", "for", "with", "you", "our", "role", "work"}
    }
    required = {skill_key(item) for item in analysis.requirements.required_skills}
    preferred = {skill_key(item) for item in analysis.requirements.preferred_skills}

    def lexical(fact: EvidenceFact) -> int:
        tokens = set(re.findall(r"[\w+#.]+", normalized(f"{fact.label} {fact.context} {fact.detail}")))
        phrase = normalized(f"{fact.label} {fact.context} {fact.detail}")
        score = len(terms & tokens)
        score += sum(4 for term in required if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", phrase))
        score += sum(2 for term in preferred if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", phrase))
        if fact.kind == "skill":
            score += 8 * (skill_key(fact.label) in required) + 3 * (skill_key(fact.label) in preferred)
        return score

    ranked = sorted(facts, key=lexical, reverse=True)
    candidates = [fact for fact in ranked if fact.kind in {"experience", "project"}][:12]
    similarity: dict[str, float] = {}
    if embedder is not None and candidates:
        texts = [f"{analysis.title}. {' '.join(analysis.responsibilities)}"[:2000]]
        texts.extend(f"{fact.label}. {fact.context}. {fact.detail}"[:2000] for fact in candidates)
        vectors = _embed(embedder, texts)
        if vectors:
            similarity = {fact.id: _cosine(vectors[0], vector) or 0.0
                          for fact, vector in zip(candidates, vectors[1:], strict=True)}
    return sorted(ranked, key=lambda fact: lexical(fact) + 3 * similarity.get(fact.id, 0), reverse=True)
