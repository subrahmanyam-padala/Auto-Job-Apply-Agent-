"""Evaluate the deterministic workflow against the checked-in fictional cases."""

import json
import math
from datetime import date
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter

from sqlalchemy.orm import Session

from backend.app.demo import demo_resume_pdf
from backend.app.models.candidate import User
from backend.app.models.jobs import Job
from backend.app.schemas.preparations import DraftPlan, MessagePlan, PreparationOptions, ResumePlan
from backend.app.services.application_materials import UnsupportedClaimError, validate_plan
from backend.app.services.draft_planner import TemplateDraftPlanner
from backend.app.services.job_matching import assess_job, score_matches
from backend.app.services.llm_extractor import LabelledResumeExtractor
from backend.app.services.pdf_parser import extract_text_from_pdf
from backend.app.services.preparation_evidence import collect_evidence
from backend.app.services.preparation_workflow import WorkflowContext, preparation_workflow
from backend.tests.test_module2 import AS_OF, DATASET, _candidate

DATA = json.loads(Path(__file__).with_name("data").joinpath("module5_evaluation.json").read_text(encoding="utf-8"))


def main() -> None:
    field_hits = field_total = 0
    for sample in DATA["resumes"]:
        info = LabelledResumeExtractor().extract(extract_text_from_pdf(demo_resume_pdf(sample["lines"])))
        actual = {
            "name": info.contact.full_name, "year": info.graduation_year, "email": info.contact.email,
            "location": info.contact.location, "skills": [skill.name for skill in info.skills],
            "availability": info.availability,
        }
        field_total += len(sample["expected"])
        field_hits += sum(actual[key] == expected for key, expected in sample["expected"].items())

    candidate = _candidate()
    decisions = []
    for sample in DATASET["jobs"]:
        job = Job(title=sample["title"], company="Example", description="Fictional job.",
                  location=sample.get("location", None if "Unspecified Location" in sample["title"] else "Bengaluru"),
                  workplace=sample.get("workplace"), requirements=sample["requirements"],
                  expires_on=date.fromisoformat(sample["expires_on"]) if sample.get("expires_on") else None)
        decisions.append(assess_job(job, candidate, AS_OF).match.eligibility == sample["expected"])

    rankings = []
    for index, item in enumerate(DATA["ranking"]):
        job = Job(id=str(index), title=item["title"], company="Example", description="Fictional job.",
                  location="Bengaluru", requirements={"required_skills": item["required"], "preferred_skills": item["preferred"]})
        rankings.append(assess_job(job, candidate, AS_OF))
    with Session() as db:
        score_matches(db, rankings, candidate, None)
    rank_order = {"eligible": 0, "uncertain": 1, "ineligible": 2}
    rankings.sort(key=lambda row: (rank_order[row.match.eligibility], -(row.match.relevance or 0)))
    target = {item["title"]: item["relevance"] for item in DATA["ranking"]}
    def dcg(grades):
        return sum((2 ** grade - 1) / math.log2(index + 2) for index, grade in enumerate(grades[:3]))

    # The fixture is composed in memory, so assign the persisted IDs the workflow normally reads.
    for kind in ("skills", "experiences", "educations"):
        for index, fact in enumerate(getattr(candidate.profile, kind)):
            fact.id = f"{kind}-{index}"
    candidate.profile.job_preferences.id = "evaluation-preferences"
    user = User(email="evaluation@example.com", profile=candidate.profile)
    _, facts = collect_evidence(user)
    selected = next(fact.id for fact in facts if fact.kind == "skill")
    alternatives = [
        (ResumePlan(skill_ids=[selected]), [], True),
        (ResumePlan(skill_ids=["skill:invented"]), [], False),
        (ResumePlan(project_ids=[selected]), [], False),
        (ResumePlan(skill_ids=[selected, selected]), [], False),
        (ResumePlan(skill_ids=[selected]), ["skill:unsupported"], False),
    ]
    validator_hits = 0
    for resume, highlights, expected in alternatives:
        try:
            validate_plan(DraftPlan(resume=resume, message=MessagePlan(focus_ids=highlights)), facts)
            accepted = True
        except UnsupportedClaimError:
            accepted = False
        validator_hits += accepted == expected

    latencies = []
    succeeded = 0
    for _ in range(20):
        start = perf_counter()
        result = preparation_workflow.invoke({}, context=WorkflowContext(
            user=user, job=rankings[0].job, catalog_job=None, options=PreparationOptions(),
            planner=TemplateDraftPlanner(), embedder=None,
        ))
        latencies.append((perf_counter() - start) * 1000)
        succeeded += result.get("status") == "awaiting_review"
    print(json.dumps({
        "offline_resume_field_exact_match": [field_hits, field_total],
        "eligibility": [sum(decisions), len(decisions)],
        "structured_ranking_ndcg_at_3": round(dcg([target[item.job.title] for item in rankings]) /
                                            dcg(sorted(target.values(), reverse=True)), 3),
        "claim_validator": [validator_hits, len(alternatives)],
        "offline_graph_completion": [succeeded, len(latencies)],
        "offline_graph_latency_ms": {"p50": round(median(latencies), 2),
                                     "p95": round(quantiles(latencies, n=100, method="inclusive")[94], 2)},
    }, indent=2))


if __name__ == "__main__":
    main()
