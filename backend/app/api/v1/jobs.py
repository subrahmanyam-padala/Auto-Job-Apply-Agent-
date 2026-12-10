from collections.abc import Iterator
from datetime import date
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from backend.app.api.deps import get_current_user, get_embedding_service
from backend.app.core.config import get_settings
from backend.app.db.session import get_db
from backend.app.models.candidate import User, utcnow
from backend.app.models.jobs import Job
from backend.app.schemas.jobs import Eligibility, JobContent, JobPage, JobRead, JobRequirements, JobURL, ManualJob
from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.job_discovery import (
    DuplicateJobError, import_posting, review_job_requirements, submit_manual_job,
)
from backend.app.services.job_eligibility import CandidateQualifications
from backend.app.services.job_matching import AssessedJob, assess_job, score_matches
from backend.app.services.job_sources import JobSourceError, adapter_for, posting_reference

router = APIRouter(prefix="/jobs", tags=["jobs"])
UserDep = Annotated[User, Depends(get_current_user)]
DbDep = Annotated[Session, Depends(get_db)]


def get_job_embedder() -> EmbeddingService | None:
    if not get_settings().GEMINI_API_KEY:
        return None
    return get_embedding_service()


def get_job_http_client() -> Iterator[httpx.Client]:
    with httpx.Client(timeout=15, follow_redirects=False) as client:
        yield client


EmbedderDep = Annotated[EmbeddingService | None, Depends(get_job_embedder)]
HttpDep = Annotated[httpx.Client, Depends(get_job_http_client)]


def _response(result: AssessedJob) -> JobRead:
    job = result.job
    content = JobContent.model_validate(job, from_attributes=True)
    origins = result.catalog_job.origins if result.catalog_job else job.origins
    return JobRead(
        **content.model_dump(), id=job.id, discovered_at=job.discovered_at,
        source_url=job.source_url, origins=origins, requirements=result.requirements,
        availability=result.state, match=result.match,
    )


def _visible_job(db: Session, job_id: str, user: User) -> Job:
    job = db.scalar(select(Job).where(Job.id == job_id, or_(Job.owner_id == user.id, Job.owner_id.is_(None))))
    if job is None:
        raise HTTPException(404, "Job not found.")
    return job


def _job_assessment(job: Job, user: User, db: Session, embedder: EmbeddingService | None = None) -> JobRead:
    candidate = CandidateQualifications(user.profile)
    catalog_job = None
    if job.owner_id:
        catalog_job = db.scalar(select(Job).where(Job.identity == job.identity, Job.owner_id.is_(None)))
    result = assess_job(job, candidate, utcnow().date(), catalog_job)
    score_matches(db, [result], candidate, embedder)
    return _response(result)


@router.post("", response_model=JobRead, status_code=201)
def create_job(payload: ManualJob, user: UserDep, db: DbDep) -> JobRead:
    try:
        job = submit_manual_job(db, user.id, payload)
    except DuplicateJobError as exc:
        raise HTTPException(409, detail={"message": "This vacancy is already saved.", "job_id": exc.job_id}) from exc
    return _job_assessment(job, user, db)


@router.post("/from-url", response_model=JobRead)
def create_job_from_url(payload: JobURL, user: UserDep, db: DbDep, client: HttpDep) -> JobRead:
    reference = posting_reference(str(payload.url))
    if reference is None:
        raise HTTPException(422, "Paste the job description and URL for this site using POST /jobs.")
    board_key, external_id = reference
    board = next((item for item in get_settings().JOB_DISCOVERY_BOARDS if item.key == board_key), None)
    if board is None:
        raise HTTPException(422, "This board is not configured. Paste the description and URL using POST /jobs.")
    try:
        job = import_posting(db, board, external_id, adapter_for(board, client))
    except JobSourceError as exc:
        raise HTTPException(502, "The job board could not be reached or returned invalid data.") from exc
    if job is None:
        raise HTTPException(404, "The job board no longer lists this posting.")
    return _job_assessment(job, user, db)


@router.get("", response_model=JobPage)
def list_jobs(
    user: UserDep, db: DbDep, embedder: EmbedderDep,
    eligibility: Eligibility | None = None,
    location: Annotated[str | None, Query(max_length=255)] = None,
    posted_after: date | None = None,
    sort: Literal["relevance", "location", "date", "eligibility"] = "relevance",
    include_inactive: bool = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> JobPage:
    jobs = db.scalars(select(Job).where(
        or_(Job.owner_id == user.id, Job.owner_id.is_(None)),
    ).options(selectinload(Job.origins))).all()
    public = {job.identity: job for job in jobs if job.owner_id is None}
    private = {job.identity: job for job in jobs if job.owner_id is not None}
    visible = public | private
    candidate = CandidateQualifications(user.profile)
    today = utcnow().date()
    results = []
    for identity, job in visible.items():
        catalog = public.get(identity) if job.owner_id else None
        if location and location.casefold() not in f"{job.location or ''} {job.workplace or ''}".casefold():
            continue
        if posted_after and (job.posted_on is None or job.posted_on < posted_after):
            continue
        result = assess_job(job, candidate, today, catalog)
        if not include_inactive and result.state in {"unavailable", "expired"}:
            continue
        if eligibility is None or result.match.eligibility == eligibility:
            results.append(result)

    eligibility_order = {Eligibility.ELIGIBLE: 0, Eligibility.UNCERTAIN: 1, Eligibility.INELIGIBLE: 2}
    results.sort(
        key=lambda result: (result.job.posted_on or date.min, result.job.discovered_at, result.job.id),
        reverse=True,
    )
    if sort == "relevance":
        score_matches(db, results, candidate, embedder)
        results.sort(key=lambda result: (
            eligibility_order[result.match.eligibility],
            -(result.match.relevance if result.match.relevance is not None else -1),
        ))
    elif sort == "location":
        results.sort(key=lambda result: (result.job.location is None, (result.job.location or "").casefold()))
    elif sort == "eligibility":
        results.sort(key=lambda result: eligibility_order[result.match.eligibility])
    page = results[offset:offset + limit]
    if sort != "relevance":
        score_matches(db, page, candidate, embedder)
    return JobPage(items=[_response(result) for result in page], total=len(results))


@router.get("/{job_id}", response_model=JobRead)
def get_job(job_id: str, user: UserDep, db: DbDep, embedder: EmbedderDep) -> JobRead:
    return _job_assessment(_visible_job(db, job_id, user), user, db, embedder)


@router.put("/{job_id}/requirements", response_model=JobRead)
def review_requirements(job_id: str, requirements: JobRequirements, user: UserDep, db: DbDep) -> JobRead:
    visible = _visible_job(db, job_id, user)
    job = review_job_requirements(db, user.id, visible, requirements)
    return _job_assessment(job, user, db)
