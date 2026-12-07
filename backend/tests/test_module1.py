import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.schemas.extraction import ExtractedResumeData
from backend.app.services.pdf_parser import extract_text_from_pdf
from backend.tests.conftest import make_pdf_bytes


def _register_and_login(client: TestClient, email: str = "candidate@example.com") -> dict[str, str]:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "strongpassword123", "full_name": "Test User"},
    )
    assert reg.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "strongpassword123"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_pdf_text_extraction_and_invalid_pdf() -> None:
    pdf_bytes = make_pdf_bytes("Aarav Sharma\nPython FastAPI Developer")
    extracted = extract_text_from_pdf(pdf_bytes)
    assert "Aarav Sharma" in extracted
    assert "Python FastAPI Developer" in extracted

    with pytest.raises(ValueError, match="empty"):
        extract_text_from_pdf(b"")

    with pytest.raises(ValueError, match="Invalid PDF"):
        extract_text_from_pdf(b"not a pdf")


def test_structured_output_validation() -> None:
    valid = ExtractedResumeData.model_validate_json(
        '{"contact": {"full_name": "Alice"}, "skills": [{"name": "Python"}]}'
    )
    assert valid.contact.full_name == "Alice"
    assert valid.skills[0].name == "Python"
    assert valid.education == []

    with pytest.raises(ValidationError):
        ExtractedResumeData.model_validate_json('{"graduation_year": "not-an-int"}')


def test_auth_and_personal_data_deletion(client: TestClient) -> None:
    unauth = client.get("/api/v1/auth/me")
    assert unauth.status_code == 401

    headers = _register_and_login(client, "delete_me@example.com")
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "delete_me@example.com"

    deleted = client.delete("/api/v1/auth/me", headers=headers)
    assert deleted.status_code == 204

    after = client.get("/api/v1/auth/me", headers=headers)
    assert after.status_code == 401


def test_resume_upload_extraction_and_evidence(client: TestClient) -> None:
    headers = _register_and_login(client, "resume_user@example.com")
    pdf_bytes = make_pdf_bytes("Aarav Sharma\nB.Tech NIT Surathkal\nPython, Docker")

    resp = client.post(
        "/api/v1/resumes/upload",
        headers=headers,
        files={"file": ("aarav_resume.pdf", pdf_bytes, "application/pdf")},
        data={"title": "Primary Backend Resume"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["title"] == "Primary Backend Resume"
    assert len(data["versions"]) == 1
    assert data["versions"][0]["version_number"] == 1

    profile_resp = client.get("/api/v1/profile", headers=headers)
    assert profile_resp.status_code == 200
    profile = profile_resp.json()
    assert profile["graduation_year"] == 2024
    assert len(profile["skills"]) == 2
    statuses = {s["name"]: s["verification_status"] for s in profile["skills"]}
    assert statuses["Python"] == "verified"
    assert statuses["Docker"] == "foundational"
    assert len(profile["evidences"]) >= 4


def test_missing_information_does_not_invent_data(client: TestClient) -> None:
    headers = _register_and_login(client, "minimal@example.com")
    pdf_bytes = make_pdf_bytes("MINIMAL_RESUME\nJane Minimal")

    resp = client.post(
        "/api/v1/resumes/upload",
        headers=headers,
        files={"file": ("minimal.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp.status_code == 201

    profile = client.get("/api/v1/profile", headers=headers).json()
    assert profile["skills"] == []
    assert profile["educations"] == []
    assert profile["experiences"] == []
    assert profile["graduation_year"] is None


def test_duplicate_resume_rejected(client: TestClient) -> None:
    headers = _register_and_login(client, "dup@example.com")
    pdf_bytes = make_pdf_bytes("Duplicate Resume Content")

    first = client.post(
        "/api/v1/resumes/upload",
        headers=headers,
        files={"file": ("resume1.pdf", pdf_bytes, "application/pdf")},
    )
    assert first.status_code == 201

    second = client.post(
        "/api/v1/resumes/upload",
        headers=headers,
        files={"file": ("resume1_copy.pdf", pdf_bytes, "application/pdf")},
    )
    assert second.status_code == 409


def test_candidate_profile_and_skill_updates(client: TestClient) -> None:
    headers = _register_and_login(client, "updater@example.com")

    patch_resp = client.patch(
        "/api/v1/profile",
        headers=headers,
        json={"location": "Hyderabad, India", "graduation_year": 2025},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["location"] == "Hyderabad, India"
    assert patch_resp.json()["graduation_year"] == 2025

    skill_resp = client.post(
        "/api/v1/profile/skills",
        headers=headers,
        json={"name": "FastAPI", "category": "Backend", "verification_status": "verified"},
    )
    assert skill_resp.status_code == 201
    skill_id = skill_resp.json()["id"]

    pref_resp = client.put(
        "/api/v1/profile/preferences",
        headers=headers,
        json={"preferred_roles": ["AI Engineer"], "remote_only": True},
    )
    assert pref_resp.status_code == 200
    assert pref_resp.json()["remote_only"] is True

    del_skill = client.delete(f"/api/v1/profile/skills/{skill_id}", headers=headers)
    assert del_skill.status_code == 204
