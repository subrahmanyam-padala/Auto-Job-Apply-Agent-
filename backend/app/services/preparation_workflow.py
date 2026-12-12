from dataclasses import dataclass
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import RetryPolicy

from backend.app.models.candidate import User, utcnow
from backend.app.models.jobs import Job
from backend.app.schemas.jobs import Eligibility, JobMatch
from backend.app.schemas.preparations import (
    ApplicationMaterials, CandidateContact, DraftPlan, EvidenceFact, JobAnalysis, PreparationOptions,
    PreparationStatus, ResumeDocument,
)
from backend.app.services.application_materials import (
    render_application, render_resume, standard_plan, validate_materials, validate_plan,
)
from backend.app.services.draft_planner import DraftPlanner, TransientDraftProviderError
from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.job_eligibility import CandidateQualifications
from backend.app.services.job_matching import assess_job
from backend.app.services.preparation_evidence import analyze_job, collect_evidence, rank_evidence


class WorkflowState(TypedDict, total=False):
    status: PreparationStatus
    error: str | None
    analysis: JobAnalysis
    eligibility: JobMatch
    contact: CandidateContact
    facts: list[EvidenceFact]
    ranked_facts: list[EvidenceFact]
    plan: DraftPlan
    standard: ResumeDocument
    resume: ResumeDocument
    materials: ApplicationMaterials
    reused_standard: bool


@dataclass
class WorkflowContext:
    user: User
    job: Job
    catalog_job: Job | None
    options: PreparationOptions
    planner: DraftPlanner
    embedder: EmbeddingService | None
    planner_calls: int = 0


def _job_analysis(state: WorkflowState, runtime: Runtime[WorkflowContext]) -> WorkflowState:
    return {"analysis": analyze_job(runtime.context.job)}


def _verify_eligibility(state: WorkflowState, runtime: Runtime[WorkflowContext]) -> WorkflowState:
    context = runtime.context
    candidate = CandidateQualifications(context.user.profile)
    assessment = assess_job(context.job, candidate, utcnow().date(), context.catalog_job)
    if assessment.match.eligibility == Eligibility.INELIGIBLE:
        return {"eligibility": assessment.match, "status": PreparationStatus.BLOCKED,
                "error": "This vacancy has an unmet mandatory requirement or is closed."}
    return {"eligibility": assessment.match}


def _retrieve_evidence(state: WorkflowState, runtime: Runtime[WorkflowContext]) -> WorkflowState:
    context = runtime.context
    contact, facts = collect_evidence(context.user)
    if not any(fact.kind not in {"availability", "authorization"} for fact in facts):
        return {"status": PreparationStatus.BLOCKED,
                "error": "Confirm at least one skill, experience, project, education or certification in your profile."}
    return {
        "contact": contact, "facts": facts, "ranked_facts": rank_evidence(state["analysis"], facts, context.embedder),
    }


def _tailor_resume(state: WorkflowState, runtime: Runtime[WorkflowContext]) -> WorkflowState:
    context = runtime.context
    context.planner_calls += 1
    plan = context.planner.plan(state["analysis"], state["ranked_facts"])
    facts = state["facts"]
    validate_plan(plan, facts)
    baseline = standard_plan(facts)
    standard = render_resume(baseline, facts, state["contact"])
    reuse = plan.resume == baseline
    resume = standard if reuse else render_resume(plan.resume, facts, state["contact"])
    return {"plan": plan, "resume": resume, "standard": standard, "reused_standard": reuse}


def _draft_application(state: WorkflowState, runtime: Runtime[WorkflowContext]) -> WorkflowState:
    return {"materials": render_application(
        state["analysis"], state["plan"], runtime.context.options, state["facts"], state["resume"],
    )}


def _validate(state: WorkflowState, runtime: Runtime[WorkflowContext]) -> WorkflowState:
    validate_materials(
        state["materials"], state["analysis"], state["plan"], runtime.context.options,
        state["facts"], state["contact"],
    )
    return {}


def _human_review(state: WorkflowState) -> WorkflowState:
    return {"status": PreparationStatus.AWAITING_REVIEW}


def _can_continue(state: WorkflowState) -> bool:
    return state.get("status") != PreparationStatus.BLOCKED


workflow_builder = StateGraph(WorkflowState, context_schema=WorkflowContext)
workflow_builder.add_node("job_analysis", _job_analysis)
workflow_builder.add_node("eligibility_verification", _verify_eligibility)
workflow_builder.add_node("evidence_retrieval", _retrieve_evidence)
workflow_builder.add_node(
    "resume_tailoring", _tailor_resume,
    retry_policy=RetryPolicy(max_attempts=2, initial_interval=0.15, jitter=False,
                             retry_on=TransientDraftProviderError),
)
workflow_builder.add_node("application_drafting", _draft_application)
workflow_builder.add_node("validation", _validate)
workflow_builder.add_node("human_review", _human_review)
workflow_builder.add_edge(START, "job_analysis")
workflow_builder.add_edge("job_analysis", "eligibility_verification")
workflow_builder.add_conditional_edges("eligibility_verification", _can_continue, {True: "evidence_retrieval", False: END})
workflow_builder.add_conditional_edges("evidence_retrieval", _can_continue, {True: "resume_tailoring", False: END})
workflow_builder.add_edge("resume_tailoring", "application_drafting")
workflow_builder.add_edge("application_drafting", "validation")
workflow_builder.add_edge("validation", "human_review")
workflow_builder.add_edge("human_review", END)
preparation_workflow = workflow_builder.compile()
