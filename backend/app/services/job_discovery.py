import hashlib
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.candidate import utcnow
from backend.app.models.jobs import PUBLIC_SCOPE, Job, JobOrigin
from backend.app.schemas.jobs import JobBoard, JobContent, JobRequirements, ManualJob
from backend.app.services.job_normalization import extract_requirements, normalized
from backend.app.services.job_sources import JobSource, SourceJob, posting_reference


class DuplicateJobError(Exception):
    def __init__(self, job_id: str) -> None:
        self.job_id = job_id


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _canonical_url(url: str) -> str:
    parts = urlsplit(url)
    query = sorted(
        (key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.casefold().startswith("utm_") and key.casefold() not in {"gclid", "fbclid", "gh_src", "lever-source"}
    )
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/") or "/", urlencode(query), ""))


def _job_identity(content: JobContent, source_url: str | None) -> str:
    app_url = str(content.application_url) if content.application_url else None
    for url in (source_url, app_url):
        if url and (reference := posting_reference(url)):
            return digest(f"posting:{reference[0]}:{reference[1]}")
    if url := app_url or source_url:
        return digest(f"url:{_canonical_url(url)}")
    fields = (content.company, content.title, content.location or "", content.description)
    return digest("\n".join(normalized(field) for field in fields))


def _job_fields(content: JobContent, source_url: str | None, requirements: JobRequirements | None) -> dict:
    fields = content.model_dump(mode="python", exclude={"source_url", "requirements"})
    fields["application_url"] = str(content.application_url) if content.application_url else None
    if fields["application_url"] and fields["application_method"] == "unknown":
        fields["application_method"] = "portal"
    fields["source_url"] = source_url
    fields["requirements"] = (requirements or extract_requirements(content.description)).model_dump(mode="json")
    return fields


def _find_job(db: Session, scope: str, identity: str) -> Job | None:
    return db.scalar(select(Job).where(Job.scope == scope, Job.identity == identity).with_for_update())


def _insert_job(db: Session, scope: str, identity: str, fields: dict) -> tuple[Job, bool]:
    existing = _find_job(db, scope, identity)
    if existing:
        return existing, False
    job = Job(
        scope=scope, identity=identity, owner_id=None if scope == PUBLIC_SCOPE else scope, **fields
    )
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError:
        existing = _find_job(db, scope, identity)
        if existing is None:
            raise
        return existing, False
    return job, True


def submit_manual_job(db: Session, user_id: str, payload: ManualJob) -> Job:
    source_url = str(payload.source_url) if payload.source_url else None
    identity = _job_identity(payload, source_url)
    fields = _job_fields(payload, source_url, payload.requirements)
    job, created = _insert_job(db, user_id, identity, fields)
    if not created:
        raise DuplicateJobError(job.id)
    db.commit()
    return job


def review_job_requirements(db: Session, user_id: str, job: Job, requirements: JobRequirements) -> Job:
    if job.owner_id is None:
        content = JobContent.model_validate(job, from_attributes=True)
        fields = _job_fields(content, job.source_url, requirements)
        job, _ = _insert_job(db, user_id, job.identity, fields)
    job.requirements = requirements.model_dump(mode="json")
    db.commit()
    return job


def _record_posting(db: Session, board: JobBoard, posting: SourceJob, seen_at: datetime) -> Job:
    # Lock the vacancy before the origin to keep concurrent detail and board imports ordered.
    origin_key = (board.key, posting.external_id)
    origin = db.get(JobOrigin, origin_key)
    fields = _job_fields(posting.content, posting.source_url, None)
    if origin is None:
        identity = _job_identity(posting.content, posting.source_url)
        job, _ = _insert_job(db, PUBLIC_SCOPE, identity, fields)
    else:
        job = db.scalar(select(Job).where(Job.id == origin.job_id).with_for_update())
    origin = db.get(JobOrigin, origin_key, populate_existing=True, with_for_update=True)
    if origin is None:
        origin = JobOrigin(
            board=board.key, external_id=posting.external_id, job=job,
            discovered_at=seen_at, source_url=posting.source_url,
            last_seen_at=seen_at, is_available=True,
        )
        db.add(origin)
    elif _with_timezone(origin.last_seen_at) <= seen_at:
        origin.last_seen_at = seen_at
        origin.source_url = posting.source_url
        origin.is_available = True
    else:
        return origin.job
    for field, value in fields.items():
        setattr(job, field, value)
    db.flush()
    return job


def _with_timezone(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _lock_board(db: Session, board: JobBoard) -> None:
    if db.get_bind().dialect.name == "postgresql":
        key = int.from_bytes(hashlib.sha256(board.key.encode()).digest()[:8], signed=True)
        db.execute(select(func.pg_advisory_xact_lock(key)))


def refresh_board(db: Session, board: JobBoard, adapter: JobSource) -> int:
    _lock_board(db, board)
    started_at = utcnow()
    postings = adapter.list_jobs(board)
    for posting in sorted(postings, key=lambda item: _job_identity(item.content, item.source_url)):
        _record_posting(db, board, posting, started_at)
    # Seen rows were stamped during the upsert. Failed and partial feeds never reach this update.
    db.execute(update(JobOrigin).where(
        JobOrigin.board == board.key, JobOrigin.is_available.is_(True), JobOrigin.last_seen_at < started_at,
    ).values(is_available=False).execution_options(synchronize_session=False))
    db.commit()
    return len(postings)


def import_posting(db: Session, board: JobBoard, external_id: str, adapter: JobSource) -> Job | None:
    _lock_board(db, board)
    seen_at = utcnow()
    origin = db.get(JobOrigin, (board.key, external_id))
    if origin and origin.is_available and seen_at - _with_timezone(origin.last_seen_at) < timedelta(minutes=15):
        return origin.job
    posting = adapter.get_job(board, external_id)
    if posting is None:
        db.execute(update(JobOrigin).where(
            JobOrigin.board == board.key, JobOrigin.external_id == external_id, JobOrigin.last_seen_at < seen_at,
        ).values(is_available=False).execution_options(synchronize_session=False))
        db.commit()
        return None
    job = _record_posting(db, board, posting, seen_at)
    db.commit()
    return job


def availability(job: Job, today: date) -> str:
    if job.expires_on and job.expires_on < today:
        return "expired"
    if not job.origins:
        return "unknown"
    return "active" if any(origin.is_available for origin in job.origins) else "unavailable"
