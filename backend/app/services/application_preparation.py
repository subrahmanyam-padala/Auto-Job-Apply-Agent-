import json
from difflib import unified_diff

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.candidate import User, utcnow
from backend.app.models.jobs import Job
from backend.app.models.preparations import ApplicationPreparation, PreparationEvent, PreparationVersion
from backend.app.schemas.jobs import Eligibility
from backend.app.schemas.preparations import (
    ApplicationMaterials, CandidateContact, DraftEdit, DraftPlan, EvidenceFact, JobAnalysis, PreparationOptions,
    PreparationStatus, ResumeComparison, ResumeDocument, ReviewDecision,
)
from backend.app.services.application_materials import (
    UnsupportedClaimError, render_application, render_resume, standard_plan, validate_materials, validate_plan,
)
from backend.app.services.draft_planner import DraftPlanner, DraftProviderError
from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.job_discovery import digest
from backend.app.services.job_eligibility import CandidateQualifications
from backend.app.services.job_matching import assess_job
from backend.app.services.preparation_evidence import analyze_job, collect_evidence
from backend.app.services.preparation_workflow import WorkflowContext, WorkflowState, preparation_workflow


class PreparationConflict(ValueError):
    """The current draft state does not permit the requested transition."""


def visible_job(db: Session, job_id: str, user_id: str) -> Job | None:
    return db.scalar(select(Job).where(Job.id == job_id, or_(Job.owner_id == user_id, Job.owner_id.is_(None))))


def _catalog_job(db: Session, job: Job) -> Job | None:
    return db.scalar(select(Job).where(Job.identity == job.identity, Job.owner_id.is_(None)))


def _job_context(db: Session, base_job: Job, user_id: str) -> tuple[Job, Job | None]:
    if base_job.owner_id is not None:
        return base_job, _catalog_job(db, base_job)
    private = db.scalar(select(Job).where(Job.identity == base_job.identity, Job.owner_id == user_id))
    return (private, base_job) if private else (base_job, None)


def find_preparation(
    db: Session, preparation_id: str, user_id: str, *, lock: bool = False,
) -> ApplicationPreparation | None:
    stmt = select(ApplicationPreparation).where(
        ApplicationPreparation.id == preparation_id, ApplicationPreparation.user_id == user_id,
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return db.scalar(stmt)


def reserve_preparation(
    db: Session, user: User, job: Job, options: PreparationOptions,
) -> ApplicationPreparation:
    parent_job = (_catalog_job(db, job) or job) if job.owner_id else job
    stmt = select(ApplicationPreparation).where(
        ApplicationPreparation.user_id == user.id, ApplicationPreparation.job_id == parent_job.id,
    )
    existing = db.scalar(stmt)
    if existing:
        return existing
    preparation = ApplicationPreparation(
        user_id=user.id, job_id=parent_job.id, status=PreparationStatus.PENDING, options=options.model_dump(mode="json"),
    )
    try:
        with db.begin_nested():
            db.add(preparation)
            db.flush()
    except IntegrityError:
        existing = db.scalar(stmt)
        if existing is None:
            raise
        return existing
    db.commit()
    return preparation


def latest_version(db: Session, preparation: ApplicationPreparation) -> PreparationVersion | None:
    return db.scalar(select(PreparationVersion).where(
        PreparationVersion.preparation_id == preparation.id,
    ).order_by(PreparationVersion.number.desc()).limit(1))


def _version_key(
    job: Job, contact: CandidateContact, facts: list[EvidenceFact], options: PreparationOptions,
) -> str:
    snapshot = {
        "job": [job.id, job.company, job.title, job.description, job.requirements, job.location, job.workplace],
        "contact": contact.model_dump(mode="json"),
        "facts": [fact.model_dump(mode="json") for fact in facts],
        "options": options.model_dump(mode="json"),
    }
    return digest(json.dumps(snapshot, sort_keys=True, ensure_ascii=False))


def _event(
    db: Session, preparation: ApplicationPreparation, step: str, outcome: str, detail: str = "",
) -> None:
    db.add(PreparationEvent(
        preparation_id=preparation.id, attempt=preparation.attempt, step=step, outcome=outcome, detail=detail,
    ))


def _save_version(
    db: Session, preparation: ApplicationPreparation, state: WorkflowState, input_key: str, origin: str,
) -> PreparationVersion:
    previous = latest_version(db, preparation)
    version = PreparationVersion(
        preparation_id=preparation.id, number=previous.number + 1 if previous else 1, origin=origin,
        reused_standard_resume=state["reused_standard"], input_key=input_key,
        plan=state["plan"].model_dump(mode="json"), materials=state["materials"].model_dump(mode="json"),
        standard_resume=state["standard"].model_dump(mode="json"),
    )
    db.add(version)
    return version


def execute_preparation(
    db: Session, preparation: ApplicationPreparation, user: User,
    planner: DraftPlanner, embedder: EmbeddingService | None, options: PreparationOptions | None = None,
) -> None:
    if options is None:
        options = PreparationOptions.model_validate(preparation.options)
    base_job = db.get(Job, preparation.job_id)
    if base_job is None:
        raise PreparationConflict("The job is no longer available.")
    job, catalog_job = _job_context(db, base_job, user.id)
    # Load database-backed records before the graph runs its nodes on worker threads.
    profile = user.profile
    if profile:
        db.refresh(profile, [
            "skills", "evidences", "educations", "experiences", "projects", "certifications", "job_preferences",
        ])
    db.refresh(job, ["origins"])
    if catalog_job:
        db.refresh(catalog_job, ["origins"])
    context = WorkflowContext(user=user, job=job, catalog_job=catalog_job, options=options,
                              planner=planner, embedder=embedder)
    preparation.attempt += 1
    preparation.approved_version = None
    preparation.options = options.model_dump(mode="json")
    state: WorkflowState = {"status": PreparationStatus.PENDING}
    try:
        for update in preparation_workflow.stream(state, context=context, stream_mode="updates"):
            for step, changes in update.items():
                if changes:
                    state.update(changes)
                blocked = state["status"] == PreparationStatus.BLOCKED
                _event(db, preparation, step, "blocked" if blocked else "completed",
                       state.get("error", "") if blocked else "")
    except (DraftProviderError, UnsupportedClaimError) as exc:
        state.update(status=PreparationStatus.FAILED, error=str(exc))
        _event(db, preparation, "validation" if isinstance(exc, UnsupportedClaimError) else "resume_tailoring",
               "failed", str(exc))
    if context.planner_calls > 1:
        _event(db, preparation, "draft_provider", "retried", f"{context.planner_calls} provider attempts.")
    preparation.status = state["status"]
    preparation.error = state.get("error")
    preparation.analysis = state["analysis"].model_dump(mode="json") if "analysis" in state else None
    preparation.eligibility = state["eligibility"].model_dump(mode="json") if "eligibility" in state else None
    if preparation.status == PreparationStatus.AWAITING_REVIEW:
        input_key = _version_key(job, state["contact"], state["facts"], options)
        _save_version(db, preparation, state, input_key, "generated")
    db.commit()


def _current_inputs(
    db: Session, preparation: ApplicationPreparation, version: PreparationVersion, user: User,
) -> tuple[JobAnalysis, CandidateContact, list[EvidenceFact], PreparationOptions, Eligibility]:
    base_job = db.get(Job, preparation.job_id)
    if base_job is None:
        raise PreparationConflict("The job is no longer available.")
    job, catalog_job = _job_context(db, base_job, user.id)
    assessment = assess_job(job, CandidateQualifications(user.profile), utcnow().date(), catalog_job)
    if assessment.match.eligibility == Eligibility.INELIGIBLE:
        raise PreparationConflict("The current vacancy has an unmet mandatory requirement or is closed.")
    options = PreparationOptions.model_validate(preparation.options)
    contact, facts = collect_evidence(user)
    if version.input_key != _version_key(job, contact, facts, options):
        raise PreparationConflict("The candidate profile or job has changed. Refresh the preparation before using this draft.")
    return analyze_job(job), contact, facts, options, assessment.match.eligibility


def check_version(
    db: Session, preparation: ApplicationPreparation, version: PreparationVersion, user: User,
) -> tuple[ApplicationMaterials, Eligibility]:
    analysis, contact, facts, options, eligibility = _current_inputs(db, preparation, version, user)
    materials = ApplicationMaterials.model_validate(version.materials)
    validate_materials(materials, analysis, DraftPlan.model_validate(version.plan), options, facts, contact)
    return materials, eligibility


def edit_preparation(
    db: Session, preparation: ApplicationPreparation, user: User, edit: DraftEdit,
) -> None:
    version = latest_version(db, preparation)
    if preparation.status != PreparationStatus.AWAITING_REVIEW or version is None or version.number != edit.base_version:
        raise PreparationConflict("Edit the latest draft while it is awaiting review.")
    analysis, contact, facts, options, _ = _current_inputs(db, preparation, version, user)
    plan = DraftPlan(resume=edit.resume, message=edit.message)
    validate_plan(plan, facts)
    if plan.model_dump(mode="json") == version.plan:
        return
    resume = render_resume(plan.resume, facts, contact)
    materials = render_application(analysis, plan, options, facts, resume)
    validate_materials(materials, analysis, plan, options, facts, contact)
    baseline = standard_plan(facts)
    _save_version(db, preparation, {
        "plan": plan, "materials": materials, "standard": render_resume(baseline, facts, contact),
        "reused_standard": plan.resume == baseline,
    }, version.input_key, "edited")
    _event(db, preparation, "candidate_edit", "completed", f"Edited draft version {version.number + 1}.")
    db.commit()


def review_preparation(
    db: Session, preparation: ApplicationPreparation, user: User, review: ReviewDecision,
) -> None:
    version = latest_version(db, preparation)
    if version is None or version.number != review.version:
        raise PreparationConflict("Review the latest draft version.")
    if review.decision == "approve" and preparation.approved_version == review.version:
        check_version(db, preparation, version, user)
        return
    if review.decision == "reject" and preparation.status == PreparationStatus.REJECTED:
        return
    if preparation.status != PreparationStatus.AWAITING_REVIEW:
        raise PreparationConflict("The draft is no longer awaiting review.")
    if review.decision == "approve":
        _, eligibility = check_version(db, preparation, version, user)
        if eligibility == Eligibility.UNCERTAIN and not review.acknowledge_uncertainty:
            raise PreparationConflict("Acknowledge the uncertain eligibility checks before approving.")
        preparation.status = PreparationStatus.APPROVED
        preparation.approved_version = version.number
        detail = (" with eligibility uncertainty acknowledged" if eligibility == Eligibility.UNCERTAIN else "")
    else:
        preparation.status = PreparationStatus.REJECTED
        detail = ""
    _event(db, preparation, "human_review", preparation.status, f"Draft version {version.number}{detail}.")
    db.commit()


def _resume_lines(resume: ResumeDocument) -> list[str]:
    lines = [resume.contact.name or "", resume.contact.email, resume.contact.phone or ""]
    for section in resume.sections:
        lines.append(section.title)
        for entry in section.entries:
            lines.extend(part for part in [entry.label, entry.context, *entry.detail.splitlines()] if part)
    return lines


def compare_resumes(
    before: ResumeDocument, after: ResumeDocument, from_version: int, to_version: int,
) -> ResumeComparison:
    before_ids = {entry.id for section in before.sections for entry in section.entries}
    after_ids = {entry.id for section in after.sections for entry in section.entries}
    common = before_ids & after_ids
    before_order = {section.title: [entry.id for entry in section.entries if entry.id in common]
                    for section in before.sections}
    after_order = {section.title: [entry.id for entry in section.entries if entry.id in common]
                   for section in after.sections}
    diff = unified_diff(
        _resume_lines(before), _resume_lines(after),
        fromfile="standard" if from_version == 0 else f"version-{from_version}",
        tofile=f"version-{to_version}", lineterm="",
    )
    return ResumeComparison(
        from_version=from_version, to_version=to_version, added_evidence_ids=sorted(after_ids - before_ids),
        removed_evidence_ids=sorted(before_ids - after_ids),
        reordered_sections=[title for title in before_order if title in after_order and before_order[title] != after_order[title]],
        unified_diff="\n".join(diff),
    )
