import logging
from dataclasses import dataclass
from datetime import date
from math import hypot, isfinite

import httpx
from google.genai.errors import APIError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.jobs import CandidateMatchEmbedding, Job
from backend.app.schemas.jobs import Eligibility, JobMatch, JobRequirements
from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.job_discovery import availability, digest
from backend.app.services.job_eligibility import CandidateQualifications, evaluate_eligibility
from backend.app.services.job_normalization import skill_key

logger = logging.getLogger(__name__)


@dataclass
class AssessedJob:
    job: Job
    requirements: JobRequirements
    state: str
    match: JobMatch
    catalog_job: Job | None = None


def assess_job(
    job: Job, candidate: CandidateQualifications, today: date, catalog_job: Job | None = None,
) -> AssessedJob:
    requirements = JobRequirements.model_validate(job.requirements)
    state = availability(job, today)
    if state == "unknown" and catalog_job:
        state = availability(catalog_job, today)
    match = evaluate_eligibility(candidate, job, requirements, today, state)
    return AssessedJob(job, requirements, state, match, catalog_job)


def _candidate_text(candidate: CandidateQualifications) -> str:
    profile = candidate.profile
    if profile is None:
        return ""
    parts = []
    if candidate.verified_skills:
        parts.append("Skills: " + ", ".join(sorted(candidate.verified_skills.values())))
    parts.extend(sorted(
        f"Experience: {item.role}. {item.description or ''}" for item in profile.experiences if item.is_verified
    ))
    parts.extend(sorted(
        f"Project: {item.title}. {item.description or ''} Skills: {', '.join(item.technologies)}"
        for item in profile.projects if item.is_verified
    ))
    if profile.job_preferences and profile.job_preferences.preferred_roles:
        parts.append("Target roles: " + ", ".join(sorted(profile.job_preferences.preferred_roles)))
    return "\n".join(parts)[:6000]


def _job_text(result: AssessedJob) -> str:
    skills = result.requirements.required_skills + result.requirements.preferred_skills
    return f"{result.job.title}\nSkills: {', '.join(skills)}\n{result.job.description}"[:6000]


def _cosine(left: list[float], right: list[float]) -> float | None:
    norms = hypot(*left) * hypot(*right)
    if not norms:
        return None
    dot = sum(a * b for a, b in zip(left, right, strict=True)) / norms
    return max(0.0, min(1.0, dot))


def _embed(embedder: EmbeddingService, texts: list[str]) -> list[list[float]] | None:
    try:
        embeddings = embedder.embed_texts(texts)
        if len(embeddings) != len(texts) or any(
            len(vector) != 768 or not all(isfinite(item) for item in vector) for vector in embeddings
        ):
            raise ValueError("Invalid embedding response.")
        return embeddings
    except (APIError, httpx.HTTPError, ValueError) as exc:
        logger.warning("Job matching embeddings are temporarily unavailable (%s).", type(exc).__name__)
        return None


def _candidate_vector(
    db: Session, candidate: CandidateQualifications, embedder: EmbeddingService,
) -> list[float] | None:
    text = _candidate_text(candidate)
    if not text:
        return None
    profile_id = candidate.profile.id
    key = digest(f"matching-v1\n{embedder.cache_namespace}\n{text}")
    cached = db.get(CandidateMatchEmbedding, profile_id)
    if cached and cached.embedding_key == key:
        return cached.embedding
    vectors = _embed(embedder, [text])
    if not vectors:
        return None
    if cached is None:
        try:
            with db.begin_nested():
                db.add(CandidateMatchEmbedding(profile_id=profile_id, embedding_key=key, embedding=vectors[0]))
                db.flush()
        except IntegrityError:
            if db.get(CandidateMatchEmbedding, profile_id) is None:
                raise
    else:
        cached.embedding_key = key
        cached.embedding = vectors[0]
    return vectors[0]


def score_matches(
    db: Session, results: list[AssessedJob], candidate: CandidateQualifications, embedder: EmbeddingService | None,
) -> None:
    rankable = [result for result in results if result.match.eligibility != Eligibility.INELIGIBLE]
    if not rankable:
        return
    similarity = {}
    changed = False
    candidate_vector = _candidate_vector(db, candidate, embedder) if embedder else None
    if candidate_vector is not None:
        changed = True
        pending = []
        for result in rankable:
            text = _job_text(result)
            job = result.job
            key = digest(f"matching-v1\n{embedder.cache_namespace}\n{text}")
            if job.embedding is not None and job.embedding_key == key:
                similarity[job.id] = _cosine(candidate_vector, job.embedding)
            else:
                pending.append((job, key, text))
        for start in range(0, len(pending), 16):
            batch = pending[start:start + 16]
            embeddings = _embed(embedder, [text for _, _, text in batch])
            if embeddings is None:
                similarity.clear()
                break
            for (job, key, _), vector in zip(batch, embeddings, strict=True):
                job.embedding = vector
                job.embedding_key = key
                similarity[job.id] = _cosine(candidate_vector, vector)
    for result in rankable:
        match = result.match
        req = result.requirements
        mandatory = len({skill_key(name) for name in req.required_skills})
        preferred = len({skill_key(name) for name in req.preferred_skills})
        possible = 2 * mandatory + preferred
        skill_score = (2 * len(match.matched_required_skills) + len(match.matched_preferred_skills)) / possible if possible else None
        semantic = similarity.get(result.job.id)
        if semantic is not None and skill_score is not None:
            value = 0.6 * semantic + 0.4 * skill_score
        else:
            value = semantic if semantic is not None else skill_score
        match.semantic_similarity = round(semantic, 4) if semantic is not None else None
        match.relevance = round(value, 4) if value is not None else None
    if changed:
        db.commit()
