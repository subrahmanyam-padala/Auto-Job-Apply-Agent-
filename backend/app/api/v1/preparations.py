from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select

from backend.app.api.v1.jobs import DbDep, EmbedderDep, UserDep
from backend.app.core.config import get_settings
from backend.app.models.preparations import ApplicationPreparation, PreparationVersion
from backend.app.schemas.preparations import (
    ApplicationMaterials, DraftEdit, EvidenceFact, PreparationCreate, PreparationOptions, PreparationRead,
    PreparationStatus, ResumeComparison, ResumeDocument, ReviewDecision, VersionRead,
)
from backend.app.services.application_materials import UnsupportedClaimError
from backend.app.services.application_preparation import (
    PreparationConflict, check_version, compare_resumes, edit_preparation, execute_preparation,
    find_preparation, latest_version, reserve_preparation, review_preparation, visible_job,
)
from backend.app.services.draft_planner import DraftPlanner, GeminiDraftPlanner, TemplateDraftPlanner
from backend.app.services.preparation_evidence import collect_evidence
from backend.app.services.resume_document import render_resume_pdf

router = APIRouter(prefix="/preparations", tags=["application preparation"])


def get_draft_planner() -> DraftPlanner:
    return GeminiDraftPlanner() if get_settings().GEMINI_API_KEY else TemplateDraftPlanner()


PlannerDep = Annotated[DraftPlanner, Depends(get_draft_planner)]


def _get_preparation(db: DbDep, preparation_id: str, user: UserDep, *, lock: bool = False) -> ApplicationPreparation:
    preparation = find_preparation(db, preparation_id, user.id, lock=lock)
    if preparation is None:
        raise HTTPException(404, "Application preparation not found.")
    return preparation


def _get_version(db: DbDep, preparation: ApplicationPreparation, number: int) -> PreparationVersion:
    version = db.get(PreparationVersion, (preparation.id, number))
    if version is None:
        raise HTTPException(404, "Draft version not found.")
    return version


def _response(db: DbDep, preparation: ApplicationPreparation) -> PreparationRead:
    return PreparationRead(
        id=preparation.id, job_id=preparation.job_id, status=preparation.status, attempt=preparation.attempt,
        options=preparation.options, analysis=preparation.analysis, eligibility=preparation.eligibility,
        error=preparation.error, approved_version=preparation.approved_version,
        latest_version=latest_version(db, preparation), history=preparation.events,
    )


@router.post("", response_model=PreparationRead, status_code=201)
def create_preparation(
    payload: PreparationCreate, user: UserDep, db: DbDep, planner: PlannerDep, embedder: EmbedderDep,
) -> PreparationRead:
    job = visible_job(db, payload.job_id, user.id)
    if job is None:
        raise HTTPException(404, "Job not found.")
    options = PreparationOptions.model_validate(payload.model_dump())
    reserved = reserve_preparation(db, user, job, options)
    preparation = _get_preparation(db, reserved.id, user, lock=True)
    if preparation.status == PreparationStatus.PENDING:
        execute_preparation(db, preparation, user, planner, embedder)
    return _response(db, preparation)


@router.get("", response_model=list[PreparationRead])
def list_preparations(
    user: UserDep, db: DbDep, offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[PreparationRead]:
    preparations = db.scalars(select(ApplicationPreparation).where(
        ApplicationPreparation.user_id == user.id,
    ).order_by(ApplicationPreparation.created_at.desc(), ApplicationPreparation.id).offset(offset).limit(limit))
    return [_response(db, preparation) for preparation in preparations]


@router.get("/{preparation_id}", response_model=PreparationRead)
def get_preparation(preparation_id: str, user: UserDep, db: DbDep) -> PreparationRead:
    return _response(db, _get_preparation(db, preparation_id, user))


@router.get("/{preparation_id}/evidence", response_model=list[EvidenceFact])
def get_evidence(preparation_id: str, user: UserDep, db: DbDep) -> list[EvidenceFact]:
    _get_preparation(db, preparation_id, user)
    _, facts = collect_evidence(user)
    return facts


@router.post("/{preparation_id}/refresh", response_model=PreparationRead)
def refresh_preparation(
    preparation_id: str, user: UserDep, db: DbDep, planner: PlannerDep, embedder: EmbedderDep,
    options: PreparationOptions | None = None,
) -> PreparationRead:
    preparation = _get_preparation(db, preparation_id, user, lock=True)
    try:
        execute_preparation(db, preparation, user, planner, embedder, options)
    except PreparationConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return _response(db, preparation)


@router.put("/{preparation_id}/draft", response_model=PreparationRead)
def edit_draft(preparation_id: str, payload: DraftEdit, user: UserDep, db: DbDep) -> PreparationRead:
    preparation = _get_preparation(db, preparation_id, user, lock=True)
    try:
        edit_preparation(db, preparation, user, payload)
    except PreparationConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except UnsupportedClaimError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _response(db, preparation)


@router.post("/{preparation_id}/review", response_model=PreparationRead)
def review_draft(preparation_id: str, payload: ReviewDecision, user: UserDep, db: DbDep) -> PreparationRead:
    preparation = _get_preparation(db, preparation_id, user, lock=True)
    try:
        review_preparation(db, preparation, user, payload)
    except (PreparationConflict, UnsupportedClaimError) as exc:
        raise HTTPException(409, str(exc)) from exc
    return _response(db, preparation)


@router.get("/{preparation_id}/versions", response_model=list[VersionRead])
def list_versions(preparation_id: str, user: UserDep, db: DbDep) -> list[PreparationVersion]:
    return _get_preparation(db, preparation_id, user).versions


@router.get("/{preparation_id}/versions/{number}", response_model=VersionRead)
def get_version(preparation_id: str, number: int, user: UserDep, db: DbDep) -> PreparationVersion:
    return _get_version(db, _get_preparation(db, preparation_id, user), number)


@router.get("/{preparation_id}/compare", response_model=ResumeComparison)
def compare(
    preparation_id: str, user: UserDep, db: DbDep,
    from_version: Annotated[int, Query(ge=0)], to_version: Annotated[int, Query(ge=1)],
) -> ResumeComparison:
    preparation = _get_preparation(db, preparation_id, user)
    target = _get_version(db, preparation, to_version)
    if from_version == 0:
        before = ResumeDocument.model_validate(target.standard_resume)
    else:
        previous = _get_version(db, preparation, from_version)
        before = ApplicationMaterials.model_validate(previous.materials).resume
    after = ApplicationMaterials.model_validate(target.materials).resume
    return compare_resumes(before, after, from_version, to_version)


@router.get("/{preparation_id}/versions/{number}/resume.pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}}})
def download_resume(preparation_id: str, number: int, user: UserDep, db: DbDep) -> Response:
    preparation = _get_preparation(db, preparation_id, user)
    version = _get_version(db, preparation, number)
    try:
        materials, _ = check_version(db, preparation, version, user)
    except (PreparationConflict, UnsupportedClaimError) as exc:
        raise HTTPException(409, str(exc)) from exc
    try:
        content = render_resume_pdf(materials.resume)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(content, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="resume-v{version.number}.pdf"',
        "Cache-Control": "private, no-store",
    })
