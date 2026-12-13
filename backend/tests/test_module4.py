import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select

from backend.app.api.v1.gmail import get_gmail_client
from backend.app.core.config import get_settings
from backend.app.main import app
from backend.app.models.applications import (
    ApplicationAudit, DeliveryDraft, FollowUpReminder, GmailConnection, GmailGrant, SubmissionAttempt,
    TrackedApplication,
)
from backend.app.models.jobs import PUBLIC_SCOPE, Job
from backend.app.services.follow_up import build_scheduler, update_due
from backend.app.services.gmail import SEND_SCOPE, SEND_URL, TOKEN_URL, USERINFO_URL, GmailClient, as_utc
from backend.tests.test_module1 import _register_and_login
from backend.tests.test_module3 import _start, _verified_skill

APPLICATIONS = "/api/v1/applications"
GMAIL = "/api/v1/gmail"
SENDER = "applicant@example.com"
RECIPIENT = "hiring@example.com"


class MockGmail:
    def __init__(self):
        self.codes = []
        self.refreshes = []
        self.messages = []
        self.outcomes = []
        self.scope = f"openid email {SEND_SCOPE}"
        self.email = SENDER
        self.subject = "google-fixture-subject"
        self.on_send = None

    def __call__(self, request):
        url = str(request.url)
        if url == TOKEN_URL:
            fields = parse_qs(request.content.decode())
            if fields["grant_type"] == ["authorization_code"]:
                self.codes.append(fields)
                return httpx.Response(200, json={
                    "access_token": "callback-token", "refresh_token": "fixture-refresh-token", "scope": self.scope,
                })
            self.refreshes.append(fields)
            assert fields["refresh_token"] == ["fixture-refresh-token"]
            return httpx.Response(200, json={"access_token": "send-token", "scope": self.scope})
        if url == USERINFO_URL:
            assert request.headers["Authorization"] == "Bearer callback-token"
            return httpx.Response(200, json={"email": self.email, "email_verified": True, "sub": self.subject})
        if url == SEND_URL:
            assert request.headers["Authorization"] == "Bearer send-token"
            if self.on_send:
                self.on_send()
            data = json.loads(request.content)["raw"]
            decoded = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
            self.messages.append(BytesParser(policy=policy.default).parsebytes(decoded))
            if self.outcomes:
                outcome = self.outcomes.pop(0)
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
            return httpx.Response(200, json={"id": "gmail-confirmed-id"})
        raise AssertionError(f"Unexpected outbound request: {url}")


@pytest.fixture(autouse=True)
def mock_gmail(monkeypatch, client):
    settings = get_settings()
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "GMAIL_CLIENT_ID", "fixture-client")
    monkeypatch.setattr(settings, "GMAIL_CLIENT_SECRET", SecretStr("fixture-secret"))
    monkeypatch.setattr(settings, "GMAIL_TOKEN_ENCRYPTION_KEY", SecretStr(Fernet.generate_key().decode()))
    provider = MockGmail()
    with httpx.Client(transport=httpx.MockTransport(provider)) as transport:
        app.dependency_overrides[get_gmail_client] = lambda: GmailClient(transport, settings)
        yield provider


def _oauth(client, headers):
    started = client.post(f"{GMAIL}/connect", headers=headers)
    assert started.status_code == 200, started.text
    return parse_qs(urlsplit(started.json()["authorization_url"]).query)


def _grant(client, args):
    return client.get(f"{GMAIL}/callback", params={"state": args["state"][0], "code": "fixture-code"})


def _connect(client, headers):
    grant = _grant(client, _oauth(client, headers))
    assert grant.status_code == 200, grant.text
    connected = client.post(f"{GMAIL}/confirm", headers=headers, json=grant.json())
    assert connected.status_code == 200, connected.text
    return connected.json()["email"]


def _vacancy(client, headers, name="Python Engineer", requirements=None):
    response = client.post("/api/v1/jobs", headers=headers, json={
        "company": "Fixture Employer", "title": name, "description": "Build software.",
        "application_url": "https://example.com/careers/" + name.replace(" ", "-").lower(),
        "requirements": requirements or {"required_skills": ["Python"]},
    })
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _preparation(client, headers, job, *, approve=True, version=1):
    prepared = _start(client, headers, job, include_cover_letter=True, form_fields=["skills"])
    root = f'/api/v1/preparations/{prepared["id"]}'
    if version == 2:
        refreshed = client.post(f"{root}/refresh", headers=headers)
        assert refreshed.json()["latest_version"]["number"] == 2
    if approve:
        result = client.post(f"{root}/review", headers=headers, json={"version": version, "decision": "approve"})
        assert result.status_code == 200 and result.json()["approved_version"] == version, result.text
    return prepared["id"]


def _track(client, headers, job):
    tracked = client.post(APPLICATIONS, headers=headers, json={"job_id": job})
    assert tracked.status_code == 201, tracked.text
    return f'{APPLICATIONS}/{tracked.json()["id"]}'


def _draft(client, headers, root, preparation_id, channel="gmail"):
    body = {"preparation_id": preparation_id, "channel": channel}
    if channel == "gmail":
        body["recipient"] = RECIPIENT
    return client.post(f"{root}/drafts", headers=headers, json=body)


def _send(client, headers, root, draft, key="send-one"):
    return client.post(f"{root}/submit", headers=headers | {"Idempotency-Key": key}, json={"draft_id": draft})


def _approve(client, headers, root, draft):
    return client.post(f"{root}/approve", headers=headers, json={"draft_id": draft})


def _email_draft(client, headers, name="Python Engineer", version=1):
    job = _vacancy(client, headers, name)
    root = _track(client, headers, job)
    response = _draft(client, headers, root, _preparation(client, headers, job, version=version))
    assert response.status_code == 201, response.text
    return root, response.json()["draft"]


def test_oauth_state_pkce_owner_confirmation_storage_and_replay(client, db_session, mock_gmail):
    owner = _register_and_login(client)
    other = _register_and_login(client, "other@example.com")
    assert client.post(f"{GMAIL}/connect").status_code == 401
    args = _oauth(client, owner)
    assert args["code_challenge_method"] == ["S256"]
    assert args["access_type"] == ["offline"]
    assert SEND_SCOPE in args["scope"][0].split()
    assert "https://www.googleapis.com/auth/gmail.readonly" not in args["scope"][0].split()
    assert client.get(f"{GMAIL}/callback", params={"state": "A" * 43, "code": "wrong"}).status_code == 409
    assert mock_gmail.codes == []
    grant = _grant(client, args)
    assert grant.headers["Cache-Control"] == "no-store"
    assert grant.status_code == 200
    verifier = mock_gmail.codes[0]["code_verifier"][0]
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    assert args["code_challenge"] == [expected]
    assert _grant(client, args).status_code == 409
    assert client.get(GMAIL, headers=owner).json()["email"] is None
    assert client.post(f"{GMAIL}/confirm", headers=other, json=grant.json()).status_code == 409
    assert client.post(f"{GMAIL}/confirm", headers=owner, json=grant.json() | {"email": RECIPIENT}).status_code == 409
    assert client.post(f"{GMAIL}/confirm", headers=owner, json=grant.json()).json() == {"email": SENDER}
    assert client.post(f"{GMAIL}/confirm", headers=owner, json=grant.json()).status_code == 409
    connection = db_session.scalars(select(GmailConnection)).one()
    assert connection.refresh_ciphertext != "fixture-refresh-token"
    cipher = Fernet(get_settings().GMAIL_TOKEN_ENCRYPTION_KEY.get_secret_value())
    assert cipher.decrypt(connection.refresh_ciphertext.encode()) == b"fixture-refresh-token"
    assert db_session.scalars(select(GmailGrant)).first() is None
    assert client.delete(GMAIL, headers=owner).status_code == 204
    assert client.get(GMAIL, headers=owner).json() == {"email": None}


def test_oauth_rejects_missing_scope_and_expired_state(client, db_session, mock_gmail):
    headers = _register_and_login(client)
    mock_gmail.scope = "openid email"
    assert _grant(client, _oauth(client, headers)).status_code == 409
    mock_gmail.scope += f" {SEND_SCOPE}"
    args = _oauth(client, headers)
    pending = db_session.scalars(select(GmailGrant)).one()
    pending.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    assert _grant(client, args).status_code == 409
    assert len(mock_gmail.codes) == 1
    assert client.get(GMAIL, headers=headers).json() == {"email": None}


def test_email_uses_exact_approved_v2_and_replay_does_not_resend(client, db_session, mock_gmail):
    owner = _register_and_login(client)
    other = _register_and_login(client, "other@example.com")
    _verified_skill(client, owner)
    assert _connect(client, owner) == SENDER
    root, draft = _email_draft(client, owner, version=2)
    assert draft["resume_version"] == 2
    assert (draft["sender"], draft["recipient"], draft["subject"]) == (
        SENDER, RECIPIENT, "Application for Python Engineer",
    )
    payload = {"draft_id": draft["id"]}
    assert _send(client, owner, root, draft["id"]).status_code == 409
    assert _approve(client, other, root, draft["id"]).status_code == 404
    assert _approve(client, owner, root, "old-draft").status_code == 409
    assert client.patch(f"{root}/outcome", headers=owner, json={"status": "submitted", "note": "test"}).status_code == 409
    assert mock_gmail.messages == []
    assert _approve(client, owner, root, draft["id"]).json()["status"] == "approved"
    pdf_url = f'{root}/drafts/{draft["id"]}/resume.pdf'
    assert client.get(pdf_url, headers=other).status_code == 404
    pdf = client.get(pdf_url, headers=owner).content
    assert hashlib.sha256(pdf).hexdigest() == draft["attachment"]["sha256"]

    def check_attempt_before_send():
        assert db_session.scalars(select(TrackedApplication)).one().status == "submission_attempted"
        assert db_session.scalars(select(SubmissionAttempt)).one().outcome == "started"

    mock_gmail.on_send = check_attempt_before_send
    sent = _send(client, owner, root, draft["id"])
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "submitted"
    assert sent.json()["latest_attempt"]["provider_message_id"] == "gmail-confirmed-id"
    assert sent.json()["submission_source"] == "gmail"
    message, = mock_gmail.messages
    assert str(message["To"]) == draft["recipient"]
    assert str(message["From"]) == draft["sender"]
    assert str(message["Subject"]) == draft["subject"]
    assert str(message["Message-ID"]).strip() == sent.json()["latest_attempt"]["message_id"]
    assert message.get_body(preferencelist=("plain",)).get_content().replace("\r\n", "\n").strip() == draft["body"]
    attachment, cover = list(message.iter_attachments())
    assert attachment.get_filename() == "resume-v2.pdf"
    assert attachment.get_payload(decode=True) == pdf
    assert cover.get_payload(decode=True).decode() == draft["cover_letter"]
    assert _send(client, owner, root, draft["id"]).json()["status"] == "submitted"
    assert _send(client, owner, root, draft["id"], "new-request").status_code == 409
    assert client.post(f"{root}/submit", headers=owner, json=payload).status_code == 422
    assert len(mock_gmail.messages) == 1
    assert client.delete("/api/v1/auth/me", headers=owner).status_code == 204
    for model in (TrackedApplication, DeliveryDraft, SubmissionAttempt, GmailConnection, ApplicationAudit):
        assert db_session.scalars(select(model)).first() is None


def test_rate_limit_retry_time_replay_and_attempt_cap(client, mock_gmail, monkeypatch):
    headers = _register_and_login(client)
    _verified_skill(client, headers)
    _connect(client, headers)
    root, draft = _email_draft(client, headers)
    second_root, second_draft = _email_draft(client, headers, name="Second Vacancy")
    _approve(client, headers, root, draft["id"])
    _approve(client, headers, second_root, second_draft["id"])
    now = [datetime.now(timezone.utc)]
    monkeypatch.setattr("backend.app.services.gmail.utcnow", lambda: now[0])
    monkeypatch.setattr("backend.app.services.application_tracking.utcnow", lambda: now[0])
    mock_gmail.outcomes = [httpx.Response(429, headers={"Retry-After": "90"}) for _ in range(3)]
    first = _send(client, headers, root, draft["id"]).json()
    assert first["status"] == "submission_failed"
    assert first["submitted_at"] is None
    assert as_utc(datetime.fromisoformat(first["latest_attempt"]["retry_at"])) == now[0] + timedelta(seconds=90)
    assert _send(client, headers, root, draft["id"]).json()["latest_attempt"]["number"] == 1
    assert _send(client, headers, root, draft["id"], "too-soon").status_code == 409
    assert _send(client, headers, second_root, second_draft["id"], "another-vacancy").status_code == 409
    for number in (2, 3):
        now[0] += timedelta(seconds=120)
        outcome = _send(client, headers, root, draft["id"], f"attempt-{number}").json()
        assert outcome["latest_attempt"]["number"] == number and outcome["status"] == "submission_failed"
    assert outcome["latest_attempt"]["retry_at"] is None
    assert _send(client, headers, root, draft["id"], "attempt-four").status_code == 409
    assert len(mock_gmail.messages) == 3
    message_ids = {str(message["Message-ID"]) for message in mock_gmail.messages}
    assert len(message_ids) == 1


def test_definitively_refused_send_can_succeed_on_approved_retry(client, mock_gmail, monkeypatch):
    headers = _register_and_login(client)
    _verified_skill(client, headers)
    _connect(client, headers)
    root, draft = _email_draft(client, headers)
    _approve(client, headers, root, draft["id"])
    now = [datetime.now(timezone.utc)]
    monkeypatch.setattr("backend.app.services.application_tracking.utcnow", lambda: now[0])
    mock_gmail.outcomes = [httpx.Response(403, json={"error": {"errors": [{"reason": "userRateLimitExceeded"}]}})]
    first = _send(client, headers, root, draft["id"]).json()
    assert first["status"] == "submission_failed"
    now[0] += timedelta(minutes=1)
    confirmed = _send(client, headers, root, draft["id"], "retry-success").json()
    assert confirmed["status"] == "submitted"
    assert confirmed["latest_attempt"]["number"] == 2
    assert confirmed["submission_reference"] == "gmail-confirmed-id"


@pytest.mark.parametrize("outcome,expected", [
    (400, "failed"), (503, "unknown"), (200, "unknown"), (None, "unknown"),
])
def test_failed_and_unknown_sends_never_claim_unconfirmed_success(client, mock_gmail, outcome, expected):
    headers = _register_and_login(client)
    _verified_skill(client, headers)
    _connect(client, headers)
    root, draft = _email_draft(client, headers)
    _approve(client, headers, root, draft["id"])
    mock_gmail.outcomes = [httpx.ReadTimeout("lost reply") if outcome is None else httpx.Response(outcome, json={})]
    result = _send(client, headers, root, draft["id"]).json()
    assert result["status"] == ("submission_failed" if expected == "failed" else "submission_attempted")
    assert result["submitted_at"] is None
    assert result["latest_attempt"]["outcome"] == expected
    assert result["latest_attempt"]["provider_message_id"] is None
    assert _send(client, headers, root, draft["id"], "try-again").status_code == 409
    assert len(mock_gmail.messages) == 1
    if expected == "unknown":
        assert _draft(client, headers, root, draft["preparation_id"], channel="manual").status_code == 409
        confirmed = client.post(f"{root}/confirm-submission", headers=headers, json={
            "draft_id": draft["id"], "confirmation": "Verified this Message-ID in Gmail Sent.",
        }).json()
        assert confirmed["status"] == "submitted"
        assert confirmed["submission_source"] == "gmail_manual"
        assert confirmed["latest_attempt"]["provider_message_id"] is None


def test_approval_is_invalid_when_preparation_or_sender_changes(client, mock_gmail):
    headers = _register_and_login(client)
    _verified_skill(client, headers)
    _connect(client, headers)
    root, draft = _email_draft(client, headers)
    assert _approve(client, headers, root, draft["id"]).status_code == 200
    mock_gmail.email = "replacement@example.com"
    mock_gmail.subject = "different-subject"
    _connect(client, headers)
    assert _send(client, headers, root, draft["id"]).status_code == 409
    replacement = _draft(client, headers, root, draft["preparation_id"]).json()["draft"]
    assert _approve(client, headers, root, replacement["id"]).status_code == 200
    prep_root = f'/api/v1/preparations/{draft["preparation_id"]}'
    assert client.post(f"{prep_root}/refresh", headers=headers).json()["latest_version"]["number"] == 2
    assert _send(client, headers, root, replacement["id"]).status_code == 409
    assert not mock_gmail.messages and not mock_gmail.refreshes


def test_manual_portal_state_audit_outcome_and_reminder(client, db_session, mock_gmail, monkeypatch):
    owner = _register_and_login(client)
    other = _register_and_login(client, "other@example.com")
    _verified_skill(client, owner)
    job = _vacancy(client, owner)
    root = _track(client, owner, job)
    local_job = db_session.get(Job, job)
    public_job = Job(scope=PUBLIC_SCOPE, identity=local_job.identity, title=local_job.title, company=local_job.company,
                     description=local_job.description, requirements=local_job.requirements,
                     application_url=local_job.application_url, application_method="portal")
    db_session.add(public_job)
    db_session.commit()
    duplicate = client.post(APPLICATIONS, headers=owner, json={"job_id": public_job.id})
    assert duplicate.status_code == 200 and duplicate.json()["id"] == root.rsplit("/", 1)[1]
    assert client.get(root, headers=other).status_code == 404
    assert client.post(f"{root}/shortlist", headers=owner).json()["status"] == "shortlisted_by_candidate"
    prep = _preparation(client, owner, job, approve=False)
    assert _draft(client, owner, root, prep, channel="manual").status_code == 409
    client.post(f"/api/v1/preparations/{prep}/review", headers=owner, json={"version": 1, "decision": "approve"})
    draft = _draft(client, owner, root, prep, channel="manual").json()["draft"]
    assert draft["application_url"] == local_job.application_url
    assert draft["form_answers"][0]["answer"] == "Python"
    reported = datetime.now(timezone(timedelta(hours=5, minutes=30))) - timedelta(minutes=1)
    confirmation = {"draft_id": draft["id"], "confirmation": "Portal confirmation #A100.",
                    "occurred_at": reported.isoformat()}
    assert client.post(f"{root}/confirm-submission", headers=owner, json=confirmation).status_code == 409
    assert _approve(client, owner, root, draft["id"]).json()["status"] == "approved"
    assert _send(client, owner, root, draft["id"]).status_code == 409
    submitted = client.post(f"{root}/confirm-submission", headers=owner, json=confirmation).json()
    assert submitted["status"] == "submitted" and submitted["submission_source"] == "manual_portal"
    assert datetime.fromisoformat(submitted["submitted_at"]) == reported
    assert client.post(f"{root}/confirm-submission", headers=owner, json=confirmation).status_code == 200
    for status in ("assessment_received", "interview_scheduled", "rejected", "offer_received"):
        outcome = client.patch(f"{root}/outcome", headers=owner, json={"status": status, "note": "Candidate verified."})
        assert outcome.json()["status"] == status
        assert outcome.json()["submitted_at"] == submitted["submitted_at"]
    assert client.get(APPLICATIONS + "?status=offer_received", headers=owner).json()[0]["status"] == "offer_received"
    log = client.get(f"{root}/audit", headers=owner).json()
    assert [item["after"] for item in log][:7] == [
        "discovered", "eligible", "shortlisted_by_candidate", "application_prepared",
        "awaiting_approval", "approved", "submitted",
    ]
    now = datetime.now(timezone.utc)
    future = (now + timedelta(hours=2)).astimezone(timezone(timedelta(hours=5, minutes=30)))
    schedule = {"remind_at": future.isoformat(), "note": "Check for an update."}
    assert client.put(f"{root}/reminder", headers=owner, json=schedule).json()["status"] == "scheduled"
    assert client.get(f"{APPLICATIONS}/reminders", headers=owner).json() == []
    later = now + timedelta(hours=3)
    monkeypatch.setattr("backend.app.services.follow_up.utcnow", lambda: later)
    assert client.get(f"{APPLICATIONS}/reminders", headers=owner).json()[0]["status"] == "due"
    assert client.get(f"{APPLICATIONS}/reminders", headers=other).json() == []
    assert update_due(db_session, later) == 1
    assert update_due(db_session, later) == 0
    assert build_scheduler().get_job("application-follow-ups").trigger.interval == timedelta(minutes=1)
    assert client.delete(f"{root}/reminder", headers=owner).status_code == 204
    assert client.get(f"{APPLICATIONS}/reminders", headers=owner).json() == []
    assert db_session.scalars(select(FollowUpReminder)).one().status == "dismissed"
    assert len(mock_gmail.messages) == 0
