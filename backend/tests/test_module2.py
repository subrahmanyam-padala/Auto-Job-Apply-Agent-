import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from backend.app.api.v1.jobs import get_job_embedder, get_job_http_client
from backend.app.core.config import Settings, get_settings
from backend.app.main import app
from backend.app.models.candidate import (
    CandidateEvidence, CandidateProfile, Education, EvidenceSourceType, Experience,
    ExperienceType, JobPreference, Skill, SkillVerificationStatus,
)
from backend.app.models.jobs import CandidateMatchEmbedding, Job, JobOrigin
from backend.app.schemas.jobs import JobBoard
from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.job_discovery import availability, refresh_board
from backend.app.services.job_eligibility import CandidateQualifications
from backend.app.services.job_matching import assess_job
from backend.app.services.job_normalization import extract_requirements, plain_description
from backend.app.services.job_scheduler import build_scheduler
from backend.app.services.job_sources import GreenhouseSource, JobSourceError, LeverSource
from backend.tests.test_module1 import _register_and_login

DATASET = json.loads((Path(__file__).parent / "data" / "module2_jobs.json").read_text(encoding="utf-8"))
AS_OF = date.fromisoformat(DATASET["as_of"])
BOARD = JobBoard(provider="greenhouse", token="example", company="Example")
LEVER_BOARD = JobBoard(provider="lever_eu", token="example", company="Example")
LEVER_UUID = "12121212-1212-1212-1212-121212121212"


def _candidate() -> CandidateQualifications:
    fixture = DATASET["candidate"]
    skills = [
        Skill(name=name, verification_status=SkillVerificationStatus.VERIFIED)
        for name in fixture["verified_skills"]
    ] + [
        Skill(name=name, verification_status=SkillVerificationStatus.FOUNDATIONAL)
        for name in fixture["foundational_skills"]
    ]
    evidence = [
        CandidateEvidence(id=f"skill-{index}", claim_type="skill", claim_text=name,
                          source_type=EvidenceSourceType.CANDIDATE_CONFIRMED)
        for index, name in enumerate(fixture["verified_skills"])
    ]
    return CandidateQualifications(CandidateProfile(
        skills=skills, evidences=evidence,
        educations=[Education(
            institution="Example University", degree=fixture["degree"], field_of_study=fixture["field_of_study"],
            end_year=fixture["graduation_year"], is_verified=True,
        )],
        experiences=[
            Experience(
                company="Example Company", role="Engineer", experience_type=ExperienceType(kind),
                start_date=date.fromisoformat(start), end_date=date.fromisoformat(end), is_verified=True,
            )
            for kind, start, end in fixture["experience"]
        ],
        job_preferences=JobPreference(
            preferred_locations=fixture["locations"], work_authorization=fixture["work_authorization"],
        ),
    ))


@pytest.mark.parametrize("sample", DATASET["jobs"], ids=lambda item: item["title"])
def test_labelled_eligibility_dataset(sample):
    job = Job(
        company="Example", title=sample["title"], description="Fictional job.",
        location=sample.get("location", "Bengaluru"), workplace=sample.get("workplace"),
        requirements=sample["requirements"],
        expires_on=date.fromisoformat(sample["expires_on"]) if sample.get("expires_on") else None,
    )
    if sample["title"] == "Engineer With Unspecified Location":
        job.location = None
    match = assess_job(job, _candidate(), AS_OF).match
    assert match.eligibility.value == sample["expected"]
    assert match.missing_preferred_skills == sample.get("missing_preferred", [])
    assert match.missing_mandatory_skills == sample.get("missing_mandatory", [])
    assert match.unconfirmed_mandatory_skills == sample.get("unconfirmed_mandatory", [])


def _greenhouse_job(job_id=1):
    return {
        "id": job_id, "internal_job_id": 101, "title": "Backend Engineer",
        "location": {"name": "Remote"}, "metadata": [{"name": "Employment Type", "value": "Full-time"}],
        "absolute_url": f"https://job-boards.greenhouse.io/example/jobs/{job_id}?gh_src=email",
        "updated_at": "2026-01-05T10:00:00Z",
        "content": "&lt;p&gt;Backend engineer&lt;/p&gt;&lt;p&gt;Required skills: Python&lt;/p&gt;",
    }


def _lever_job(job_id=LEVER_UUID):
    return {
        "id": job_id, "text": "API Engineer", "categories": {
            "allLocations": ["Bengaluru", "Hyderabad"], "commitment": "Full-time",
        },
        "createdAt": 1767607200000, "descriptionPlain": "Work on public APIs.",
        "lists": [
            {"text": "Requirements", "content": "<li>2+ years of experience</li><li>Required skills: Python</li>"},
            {"text": "Nice to have", "content": "<li>5 years of experience</li>"},
        ],
        "workplaceType": "hybrid", "hostedUrl": f"https://jobs.eu.lever.co/example/{job_id}",
        "applyUrl": f"https://jobs.eu.lever.co/example/{job_id}/apply",
    }


def test_greenhouse_normalization():
    def respond(request):
        assert request.url.host == "boards-api.greenhouse.io"
        assert request.url.params["content"] == "true"
        prospect = _greenhouse_job(2) | {"internal_job_id": None}
        return httpx.Response(200, json={"jobs": [_greenhouse_job(), prospect], "meta": {"total": 2}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        job, = GreenhouseSource(client).list_jobs(BOARD)
    assert job.content.company == "Example"
    assert job.content.posted_on is None
    assert job.content.workplace == "remote"
    assert job.content.employment_type == "Full-time"
    assert job.content.description == "Backend engineer\nRequired skills: Python"
    assert extract_requirements(job.content.description).required_skills == ["Python"]


def test_lever_pagination_and_normalization():
    calls = []

    def respond(request):
        assert request.url.host == "api.eu.lever.co"
        calls.append(request.url.params["skip"])
        assert request.url.params["mode"] == "json"
        return httpx.Response(200, json=[_lever_job()] if calls[-1] == "0" else [])

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        source = LeverSource(client)
        source.page_size = 1
        job, = source.list_jobs(LEVER_BOARD)
    assert calls == ["0", "1"]
    assert job.content.workplace == "hybrid"
    assert job.content.posted_on == date(2026, 1, 5)
    assert job.content.location == "Bengaluru; Hyderabad"
    assert str(job.content.application_url).endswith("/apply")
    req = extract_requirements(job.content.description)
    assert req.required_skills == ["Python"]
    assert req.minimum_experience_years == 2


def test_parser_only_applies_clear_hard_requirements():
    text = plain_description(
        "<script>Required skills: Fake</script><p>Required skills: Python or Java</p>"
        "<p>Minimum degree: Bachelor's degree in Computer Science</p>"
        "<p>Graduation years: 2023–2025</p><p>Preferred skills: Docker, Redis</p>"
    )
    req = extract_requirements(text)
    assert req.review_required
    assert req.minimum_degree == "bachelor"
    assert req.fields_of_study == ["Computer Science"]
    assert (req.graduation_year_min, req.graduation_year_max) == (2023, 2025)
    assert req.required_skills == []
    assert req.preferred_skills == ["Docker", "Redis"]


def test_discovery_deduplicates_expires_and_recovers_from_source_failures(db_session):
    response = httpx.Response(200, json={"jobs": [_greenhouse_job()], "meta": {"total": 1}})

    def respond(_):
        return httpx.Response(response.status_code, content=response.content)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        source = GreenhouseSource(client)
        assert refresh_board(db_session, BOARD, source) == 1
        job = db_session.scalars(select(Job)).one()
        discovered_at = job.discovered_at
        assert refresh_board(db_session, BOARD, source) == 1
        assert db_session.scalars(select(Job)).one().id == job.id
        assert job.discovered_at == discovered_at
        response = httpx.Response(200, json={"jobs": [], "meta": {"total": 1}})
        with pytest.raises(JobSourceError):
            refresh_board(db_session, BOARD, source)
        assert availability(job, AS_OF) == "active"
        response = httpx.Response(429)
        with pytest.raises(JobSourceError):
            refresh_board(db_session, BOARD, source)
        assert availability(job, AS_OF) == "active"
        response = httpx.Response(200, json={"jobs": [], "meta": {"total": 0}})
        assert refresh_board(db_session, BOARD, source) == 0
        assert availability(job, AS_OF) == "unavailable"
        response = httpx.Response(200, json={"jobs": [_greenhouse_job()]})
        assert refresh_board(db_session, BOARD, source) == 1
        assert availability(job, AS_OF) == "active"
        assert db_session.scalars(select(JobOrigin)).one().discovered_at <= job.origins[0].last_seen_at


def test_manual_duplicates_and_candidate_ownership(client, db_session):
    owner = _register_and_login(client)
    other = _register_and_login(client, "other@example.com")
    assert client.get("/api/v1/jobs").status_code == 401
    payload = {
        "title": "Python Developer", "company": "Example", "description": "Build Python APIs.",
        "application_url": "https://example.com/jobs/12?utm_source=sample", "requirements": {},
    }
    created = client.post("/api/v1/jobs", headers=owner, json=payload)
    assert created.status_code == 201
    assert created.json()["match"]["eligibility"] == "eligible"
    job_id = created.json()["id"]
    payload["application_url"] = "https://example.com/jobs/12?utm_medium=test#apply"
    duplicate = client.post("/api/v1/jobs", headers=owner, json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["job_id"] == job_id
    assert client.get(f"/api/v1/jobs/{job_id}", headers=other).status_code == 404
    assert client.get("/api/v1/jobs", headers=other).json()["total"] == 0
    assert client.post("/api/v1/jobs", headers=other, json=payload).status_code == 201
    assert client.delete("/api/v1/auth/me", headers=owner).status_code == 204
    assert db_session.get(Job, job_id) is None
    assert client.get("/api/v1/jobs", headers=other).json()["total"] == 1


def test_url_import_and_private_review(client, db_session, monkeypatch):
    headers = _register_and_login(client)
    other = _register_and_login(client, "reader@example.com")
    monkeypatch.setattr(get_settings(), "JOB_DISCOVERY_BOARDS", [BOARD])
    calls = []

    def respond(request):
        calls.append(str(request.url))
        return httpx.Response(200, json=_greenhouse_job())

    with httpx.Client(transport=httpx.MockTransport(respond)) as mock_client:
        app.dependency_overrides[get_job_http_client] = lambda: mock_client
        imported = client.post("/api/v1/jobs/from-url", headers=headers,
                               json={"url": "https://boards.greenhouse.io/example/jobs/1"})
        assert imported.status_code == 200
        assert imported.json()["origins"][0]["board"] == BOARD.key
        assert imported.json()["match"]["eligibility"] == "uncertain"
        other_url = client.post("/api/v1/jobs/from-url", headers=headers, json={"url": "https://example.com/job/1"})
        assert other_url.status_code == 422
        assert calls == ["https://boards-api.greenhouse.io/v1/boards/example/jobs/1"]
    public_id = imported.json()["id"]
    reviewed = client.put(f"/api/v1/jobs/{public_id}/requirements", headers=headers, json={})
    assert reviewed.status_code == 200
    assert reviewed.json()["id"] != public_id
    assert reviewed.json()["match"]["eligibility"] == "eligible"
    assert client.get("/api/v1/jobs", headers=headers).json()["total"] == 1
    assert client.get(f"/api/v1/jobs/{public_id}", headers=other).json()["requirements"]["review_required"]
    origin = db_session.scalars(select(JobOrigin)).one()
    origin.is_available = False
    db_session.commit()
    assert client.get("/api/v1/jobs", headers=headers).json()["total"] == 0
    inactive = client.get("/api/v1/jobs?include_inactive=true", headers=headers).json()["items"][0]
    assert inactive["match"]["eligibility"] == "ineligible"


class RankingEmbedder(EmbeddingService):
    def __init__(self):
        self.inputs = []

    def embed_text(self, text):
        self.inputs.append(text)
        vector = [0.0] * 768
        vector[1 if "Generic" in text else 0] = 1.0
        return vector


def test_ranker_blocks_mandatory_failures_and_uses_candidate_evidence(client, db_session):
    headers = _register_and_login(client)
    embedder = RankingEmbedder()
    app.dependency_overrides[get_job_embedder] = lambda: embedder
    assert client.post("/api/v1/profile/skills", headers=headers, json={
        "name": "Python", "verification_status": "verified",
    }).status_code == 201
    for title, req, location, posted in [
        ("Generic Assistant", {"required_skills": ["Python"]}, "Hyderabad", "2026-01-01"),
        ("Python Engineer", {"required_skills": ["Python"], "preferred_skills": ["Docker"]}, "Bengaluru", "2026-01-03"),
        ("Perfect Semantic But C++ Required", {"required_skills": ["C++"]}, "Pune", "2026-01-05"),
    ]:
        saved = client.post("/api/v1/jobs", headers=headers, json={
            "title": title, "requirements": req, "location": location, "posted_on": posted,
            "company": "Example", "description": "Build software.",
        })
        assert saved.status_code == 201

    ranked = client.get("/api/v1/jobs", headers=headers).json()["items"]
    assert [job["title"] for job in ranked] == [
        "Python Engineer", "Generic Assistant", "Perfect Semantic But C++ Required",
    ]
    relevant = ranked[0]["match"]
    assert relevant["semantic_similarity"] == 1
    assert relevant["relevance"] == pytest.approx(0.8667)
    assert relevant["checks"][0]["evidence_ids"]
    assert ranked[-1]["match"]["relevance"] is None
    assert ranked[-1]["match"]["missing_mandatory_skills"] == ["C++"]
    assert all("C++" not in text for text in embedder.inputs)
    calls = len(embedder.inputs)
    assert client.get("/api/v1/jobs", headers=headers).status_code == 200
    assert len(embedder.inputs) == calls
    assert db_session.scalars(select(CandidateMatchEmbedding)).one()
    query = "/api/v1/jobs?eligibility=eligible&location=Bengaluru&posted_after=2026-01-02"
    assert client.get(query, headers=headers).json()["total"] == 1
    assert client.get("/api/v1/jobs?sort=date&limit=1", headers=headers).json()["items"][0]["title"].endswith("Required")
    assert client.get("/api/v1/jobs?sort=location&offset=1&limit=1", headers=headers).json()["items"][0]["location"] == "Hyderabad"
    assert client.get("/api/v1/jobs?sort=eligibility", headers=headers).json()["items"][-1]["match"]["eligibility"] == "ineligible"
    assert client.get("/api/v1/jobs?posted_after=invalid", headers=headers).status_code == 422
    assert client.delete("/api/v1/auth/me", headers=headers).status_code == 204
    assert db_session.scalars(select(CandidateMatchEmbedding)).first() is None


def test_candidate_confirmation_changes_matching_and_invalidates_embedding_cache(client):
    headers = _register_and_login(client)
    embedder = RankingEmbedder()
    app.dependency_overrides[get_job_embedder] = lambda: embedder
    skill = client.post("/api/v1/profile/skills", headers=headers, json={"name": "Python"})
    assert skill.status_code == 201
    job = client.post("/api/v1/jobs", headers=headers, json={
        "company": "Example", "title": "Python Engineer", "description": "Build Python services.",
        "requirements": {"required_skills": ["Python"], "graduation_year_min": 2024},
    }).json()
    assert job["match"]["eligibility"] == "uncertain"
    assert client.patch(f'/api/v1/profile/skills/{skill.json()["id"]}', headers=headers,
                        json={"verification_status": "verified"}).status_code == 200
    assert client.patch("/api/v1/profile", headers=headers, json={"graduation_year": 2024}).status_code == 200
    job_path = f'/api/v1/jobs/{job["id"]}'
    confirmed = client.get(job_path, headers=headers).json()["match"]
    assert confirmed["eligibility"] == "eligible"
    assert all(check["evidence_ids"] for check in confirmed["checks"])
    assert any("Skills: Python" == text for text in embedder.inputs)
    assert client.post("/api/v1/profile/skills", headers=headers,
                       json={"name": "Java", "verification_status": "verified"}).status_code == 201
    assert client.get(job_path, headers=headers).status_code == 200
    assert any("Skills: Java, Python" == text for text in embedder.inputs)


def test_scheduler_configuration():
    task = build_scheduler(Settings(JOB_DISCOVERY_INTERVAL_MINUTES=30)).get_job("job-discovery")
    assert task is not None
    assert task.trigger.interval == timedelta(minutes=30)
    assert task.max_instances == 1
    assert datetime.now(timezone.utc) >= task.next_run_time
    assert task.coalesce is True
