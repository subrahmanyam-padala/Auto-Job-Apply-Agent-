from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.api.deps import get_embedding_service, get_resume_extractor
from backend.app.core.config import Settings, get_settings
from backend.app.core.http import RequestControls
from backend.app.demo import demo_resume_pdf
from backend.app.main import app
from backend.app.models.applications import ApplicationAudit, FollowUpReminder, TrackedApplication
from backend.app.models.candidate import ResumeVersion
from backend.app.models.jobs import PUBLIC_SCOPE, Job, JobOrigin
from backend.app.models.operations import BackgroundRun
from backend.app.services.llm_extractor import LabelledResumeExtractor
from backend.tests.test_module1 import _register_and_login
from backend.tests.test_module3 import _verified_skill
from backend.tests.test_module4 import _draft, _preparation, _track, _vacancy


def test_offline_pdf_storage_version_dedup_download_and_delete(client, db_session):
    owner = _register_and_login(client)
    other = _register_and_login(client, "other@example.com")
    app.dependency_overrides[get_resume_extractor] = LabelledResumeExtractor
    app.dependency_overrides[get_embedding_service] = lambda: None
    first = demo_resume_pdf(["Name: Example Candidate", "Skills: Python", "Graduation year: 2024"])
    second = demo_resume_pdf(["Name: Example Candidate", "Skills: Python, SQL"])
    uploaded = client.post("/api/v1/resumes/upload", headers=owner, files={"file": ("same.pdf", first, "application/pdf")})
    assert uploaded.status_code == 201
    resume = uploaded.json()["id"]
    version_two = client.post("/api/v1/resumes/upload", headers=owner, data={"resume_id": resume},
                              files={"file": ("same.pdf", second, "application/pdf")})
    assert version_two.status_code == 201 and len(version_two.json()["versions"]) == 2
    assert client.post("/api/v1/resumes/upload", headers=owner, data={"resume_id": resume},
                       files={"file": ("renamed.pdf", second, "application/pdf")}).status_code == 409
    path = f"/api/v1/resumes/{resume}/versions"
    assert client.get(f"{path}/1/pdf", headers=owner).content == first
    assert client.get(f"{path}/2/pdf", headers=owner).content == second
    assert client.get(f"{path}/2/pdf", headers=other).status_code == 404
    assert client.get("/api/v1/profile", headers=owner).json()["skills"][0]["verification_status"] == "unconfirmed"
    user_id = client.get("/api/v1/auth/me", headers=owner).json()["id"]
    legacy_file = Path(get_settings().UPLOAD_DIR, user_id, "v1_legacy.PDF")
    legacy_file.parent.mkdir(parents=True)
    legacy_file.write_bytes(first)
    assert client.delete("/api/v1/auth/me", headers=owner).status_code == 204
    assert db_session.scalars(select(ResumeVersion)).first() is None
    assert not legacy_file.exists()


def test_analytics_and_calendar_use_owned_confirmed_submissions(client, db_session):
    now = datetime.now(timezone.utc)
    owner = _register_and_login(client)
    other = _register_and_login(client, "other@example.com")
    _verified_skill(client, owner)
    first_job = _vacancy(client, owner)
    second_job = _vacancy(client, owner, "Data Platform Engineer")
    first = _track(client, owner, first_job)
    second = _track(client, owner, second_job)
    assert client.post(f"{first}/shortlist", headers=owner).status_code == 200
    assert client.get("/api/v1/analytics", headers=owner).json()["response_rate"] is None
    completed = db_session.get(TrackedApplication, first.rsplit("/", 1)[1])
    without_reply = db_session.get(TrackedApplication, second.rsplit("/", 1)[1])
    for tracked in (completed, without_reply):
        tracked.status = "submitted"
        tracked.submitted_at = now
        tracked.submission_source = "manual_portal"
    db_session.commit()
    interview = now + timedelta(days=2)
    recorded = client.patch(f"{first}/outcome", headers=owner, json={
        "status": "interview_scheduled", "interview_at": interview.isoformat(), "note": "Confirmed appointment.",
    })
    assert recorded.status_code == 200
    assert client.post(f"{first}/responses", headers=owner, json={"note": "Recruiter confirmed."}).status_code == 200
    reminder = client.put(f"{first}/reminder", headers=owner, json={
        "remind_at": (now + timedelta(days=3)).isoformat(), "note": "Follow up.",
    })
    assert reminder.status_code == 200
    data = client.get("/api/v1/analytics", headers=owner).json()
    assert (data["discovered"], data["eligible"], data["candidate_shortlisted"], data["submitted"]) == (2, 2, 1, 2)
    assert (data["interviews"], data["recruiter_responses"], data["interview_conversion_rate"], data["response_rate"]) == (1, 1, .5, .5)
    assert data["by_source"] == [{"label": "Manual", "count": 2}]
    assert client.get("/api/v1/analytics", headers=other).json()["submitted"] == 0
    query = f"?start={now.date()}&end={(now + timedelta(days=4)).date()}"
    calendar = client.get("/api/v1/calendar" + query, headers=owner)
    assert calendar.status_code == 200, calendar.text
    assert [item["kind"] for item in calendar.json()] == ["interview", "follow_up"]
    assert client.get("/api/v1/calendar" + query, headers=other).json() == []
    corrected = client.patch(f"{first}/outcome", headers=owner, json={
        "status": "submitted", "note": "Corrected a scheduling error.", "correct_previous": True,
    })
    assert corrected.status_code == 200
    assert client.get("/api/v1/analytics", headers=owner).json()["interviews"] == 0
    assert client.get("/api/v1/analytics?start=0001-01-01", headers=owner).status_code == 422
    assert db_session.scalars(select(FollowUpReminder)).first() is not None
    assert db_session.scalars(select(ApplicationAudit).where(ApplicationAudit.action == "candidate_status_corrected")).first()


def test_worker_states_and_app_rate_control(client, db_session):
    headers = _register_and_login(client)
    now = datetime.now(timezone.utc)
    db_session.add(BackgroundRun(name="follow_ups", status="succeeded",
                                 started_at=now - timedelta(minutes=15), finished_at=now - timedelta(minutes=14)))
    db_session.commit()
    statuses = {item["name"]: item["status"] for item in client.get("/api/v1/background", headers=headers).json()}
    assert statuses == {"job_discovery": "disabled", "follow_ups": "stale"}
    limited = FastAPI()
    limited.add_middleware(RequestControls, settings=Settings(AUTH_REQUESTS_PER_MINUTE=1, API_REQUESTS_PER_MINUTE=4))

    @limited.post("/api/v1/auth/login")
    def dummy_login():
        return {"status": "ok"}

    with TestClient(limited) as limited_client:
        assert limited_client.post("/api/v1/auth/login").status_code == 200
        response = limited_client.post("/api/v1/auth/login")
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "60"
        assert response.headers["X-Request-ID"]


def test_profile_record_correction_is_scoped_to_its_owner(client):
    owner = _register_and_login(client)
    other = _register_and_login(client, "other@example.com")
    created = client.post("/api/v1/profile/projects", headers=owner, json={"title": "Sample Project"})
    project = created.json()["id"]
    path = f"/api/v1/profile/records/projects/{project}"
    assert client.patch(path, headers=other, json={"title": "Changed"}).status_code == 404
    edited = client.patch(path, headers=owner, json={"title": "Corrected Project", "is_verified": True})
    assert edited.status_code == 200 and edited.json()["title"] == "Corrected Project"


def test_approval_queue_filters_before_pagination(client, db_session):
    owner = _register_and_login(client)
    other = _register_and_login(client, "other@example.com")
    statuses = ("submitted", "application_prepared", "awaiting_approval", "approved",
                "submission_attempted", "submission_failed")
    now = datetime.now(timezone.utc)
    ids = []
    for index, status in enumerate(statuses):
        job = _vacancy(client, owner, f"Queue fixture {index}")
        application_id = _track(client, owner, job).rsplit("/", 1)[1]
        tracked = db_session.get(TrackedApplication, application_id)
        tracked.created_at = now - timedelta(seconds=index)
        tracked.status = status
        ids.append(application_id)
    db_session.commit()

    path = "/api/v1/applications"
    tracker = client.get(path, headers=owner, params={"limit": 2})
    first_page = client.get(path, headers=owner, params={"approval_queue": True, "limit": 2})
    second_page = client.get(path, headers=owner, params={"approval_queue": True, "limit": 2, "offset": 2})
    assert [item["id"] for item in tracker.json()] == ids[:2]
    assert [item["id"] for item in first_page.json()] == ids[2:4]
    assert [item["id"] for item in second_page.json()] == ids[4:]
    assert client.get(path, headers=other, params={"approval_queue": True}).json() == []


def test_delivery_finds_approved_preparation_by_vacancy_and_owner(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "GEMINI_API_KEY", None)
    owner = _register_and_login(client)
    other = _register_and_login(client, "other@example.com")
    _verified_skill(client, owner)
    _verified_skill(client, other)
    private_job = db_session.get(Job, _vacancy(client, owner))
    preparation = _preparation(client, owner, private_job.id)
    now = datetime.now(timezone.utc)
    # The same vacancy enters the public catalog after the candidate prepares the private copy.
    public_job = Job(
        scope=PUBLIC_SCOPE, identity=private_job.identity, title=private_job.title, company=private_job.company,
        description=private_job.description, requirements=private_job.requirements,
        application_method="portal", application_url=private_job.application_url,
        origins=[JobOrigin(board="greenhouse:fixture", external_id="1", source_url=private_job.application_url,
                           discovered_at=now, last_seen_at=now, is_available=True)],
    )
    db_session.add(public_job)
    db_session.commit()
    unrelated = _preparation(client, owner, _vacancy(client, owner, "Unrelated Engineer"))
    assert client.get("/api/v1/preparations?limit=1", headers=owner).json()[0]["id"] == unrelated
    _preparation(client, other, public_job.id)

    root = _track(client, owner, public_job.id)
    path = f"{root}/approved-preparations"
    assert client.get(root, headers=owner).json()["job_id"] == public_job.id != private_job.id
    result = client.get(path, headers=owner)
    assert result.status_code == 200, result.text
    assert result.json() == [{"id": preparation, "job_title": private_job.title, "approved_version": 1}]
    assert client.get(path, headers=other).status_code == 404
    assert _draft(client, owner, root, preparation, channel="manual").status_code == 201
