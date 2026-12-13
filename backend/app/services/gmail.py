import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime, parsedate_to_datetime
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.core.config import Settings
from backend.app.models.applications import DeliveryDraft, GmailConnection, GmailGrant
from backend.app.models.candidate import User, utcnow
from backend.app.schemas.applications import GmailConfirm, GmailGrantRead
from backend.app.services.job_discovery import digest

SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
RATE_LIMIT_REASONS = {"rateLimitExceeded", "userRateLimitExceeded"}


class GmailConfigurationError(ValueError):
    pass


class GmailAuthorizationError(ValueError):
    pass


@dataclass(frozen=True)
class GmailOutcome:
    outcome: str
    code: str | None = None
    provider_id: str | None = None
    retryable: bool = False
    retry_after: datetime | None = None


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _json(response: httpx.Response) -> dict:
    try:
        value = response.json()
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _retry_after(response: httpx.Response) -> datetime | None:
    value = response.headers.get("Retry-After", "")
    try:
        if value.isascii() and value.isdigit():
            return utcnow() + timedelta(seconds=int(value))
        if value:
            return as_utc(parsedate_to_datetime(value))
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def make_email(draft: DeliveryDraft, message_id: str) -> str:
    preview = draft.preview
    message = EmailMessage(policy=SMTP)
    message["From"] = preview["sender"]
    message["To"] = preview["recipient"]
    message["Subject"] = preview["subject"]
    message["Message-ID"] = message_id
    message["Date"] = format_datetime(as_utc(draft.created_at))
    message.set_content(preview["body"])
    message.add_attachment(draft.resume_pdf, maintype="application", subtype="pdf",
                           filename=preview["attachment"]["filename"])
    if preview.get("cover_letter_attachment"):
        message.add_attachment(preview["cover_letter"].encode(), maintype="text", subtype="plain",
                               filename=preview["cover_letter_attachment"]["filename"], params={"charset": "utf-8"})
    return _b64url(message.as_bytes())


class GmailClient:
    def __init__(self, http: httpx.Client, settings: Settings) -> None:
        self.http = http
        self.settings = settings

    def _cipher(self) -> Fernet:
        if not self.settings.GMAIL_CLIENT_ID or not self.settings.GMAIL_CLIENT_SECRET.get_secret_value():
            raise GmailConfigurationError("Configure the Gmail OAuth client first.")
        try:
            return Fernet(self.settings.GMAIL_TOKEN_ENCRYPTION_KEY.get_secret_value())
        except (ValueError, TypeError) as exc:
            raise GmailConfigurationError("Configure a valid Gmail token encryption key.") from exc

    def _decrypt(self, value: str) -> str:
        try:
            return self._cipher().decrypt(value.encode()).decode()
        except (InvalidToken, UnicodeError) as exc:
            raise GmailConfigurationError("The Gmail grant cannot be read. Reconnect the Gmail account.") from exc

    def _token(self, fields: dict) -> dict:
        try:
            response = self.http.post(TOKEN_URL, data={
                **fields, "client_id": self.settings.GMAIL_CLIENT_ID,
                "client_secret": self.settings.GMAIL_CLIENT_SECRET.get_secret_value(),
            })
        except httpx.HTTPError as exc:
            raise GmailAuthorizationError("Google OAuth is temporarily unavailable.") from exc
        token = _json(response)
        if not response.is_success or not isinstance(token.get("access_token"), str) or not token["access_token"]:
            raise GmailAuthorizationError("Google did not authorize Gmail access. Reconnect the account.")
        scope = token.get("scope")
        if scope is not None and (not isinstance(scope, str) or SEND_SCOPE not in scope.split()):
            raise GmailAuthorizationError("Grant permission for Gmail sending to continue.")
        return token

    def begin(self, db: Session, user_id: str) -> str:
        cipher = self._cipher()
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        db.execute(select(User.id).where(User.id == user_id).with_for_update())
        db.execute(delete(GmailGrant).where(GmailGrant.user_id == user_id))
        db.add(GmailGrant(
            state_hash=digest(state), user_id=user_id, verifier_ciphertext=cipher.encrypt(verifier.encode()).decode(),
            expires_at=utcnow() + timedelta(minutes=10),
        ))
        db.commit()
        parameters = {
            'client_id': self.settings.GMAIL_CLIENT_ID, 'redirect_uri': self.settings.GMAIL_REDIRECT_URI,
            'response_type': 'code', 'scope': f'openid email {SEND_SCOPE}', 'state': state,
            'code_challenge': _b64url(hashlib.sha256(verifier.encode()).digest()), 'code_challenge_method': 'S256',
            'access_type': 'offline', 'prompt': 'consent select_account',
        }
        return f"{AUTH_URL}?{urlencode(parameters)}"

    def callback(self, db: Session, state: str, code: str | None) -> GmailGrantRead:
        grant = db.get(GmailGrant, digest(state), with_for_update=True, populate_existing=True)
        if grant is None or not grant.verifier_ciphertext or as_utc(grant.expires_at) <= utcnow():
            raise GmailAuthorizationError("The authorization request expired or was already used.")
        verifier = self._decrypt(grant.verifier_ciphertext)
        grant.verifier_ciphertext = None
        db.commit()
        if not code:
            raise GmailAuthorizationError("Google consent was declined.")
        token = self._token({
            "code": code, "code_verifier": verifier, "redirect_uri": self.settings.GMAIL_REDIRECT_URI,
            "grant_type": "authorization_code",
        })
        if not isinstance(token.get("refresh_token"), str) or not token["refresh_token"]:
            raise GmailAuthorizationError("Google did not return offline access. Reconnect and grant consent.")
        if SEND_SCOPE not in (token.get("scope") or "").split():
            raise GmailAuthorizationError("Google did not confirm the Gmail send scope.")
        try:
            response = self.http.get(USERINFO_URL, headers={"Authorization": f"Bearer {token['access_token']}"})
            identity = _json(response)
            email = TypeAdapter(EmailStr).validate_python(identity.get("email"))
        except (httpx.HTTPError, ValidationError) as exc:
            raise GmailAuthorizationError("Google could not verify the sender email.") from exc
        subject = identity.get("sub")
        if (not response.is_success or identity.get("email_verified") is not True
                or not isinstance(subject, str) or not 0 < len(subject) <= 255):
            raise GmailAuthorizationError("Google could not verify the sender email.")
        grant = db.get(GmailGrant, digest(state), with_for_update=True, populate_existing=True)
        if grant is None or as_utc(grant.expires_at) <= utcnow():
            raise GmailAuthorizationError("The authorization request expired. Start a new connection.")
        confirmation = secrets.token_urlsafe(32)
        grant.confirmation_hash = digest(confirmation)
        grant.subject = subject
        grant.email = email
        grant.refresh_ciphertext = self._cipher().encrypt(token["refresh_token"].encode()).decode()
        db.commit()
        return GmailGrantRead(email=email, connection_code=confirmation)

    def confirm(self, db: Session, user_id: str, payload: GmailConfirm) -> GmailConnection:
        db.execute(select(User.id).where(User.id == user_id).with_for_update())
        grant = db.scalar(select(GmailGrant).where(
            GmailGrant.user_id == user_id, GmailGrant.confirmation_hash == digest(payload.connection_code),
        ).with_for_update())
        if (grant is None or as_utc(grant.expires_at) <= utcnow() or not grant.refresh_ciphertext
                or payload.email.casefold() != (grant.email or "").casefold()):
            raise GmailAuthorizationError("The sender confirmation is invalid or expired.")
        connection = db.get(GmailConnection, user_id)
        if connection is None:
            connection = GmailConnection(user_id=user_id)
            db.add(connection)
        elif connection.subject != grant.subject:
            connection.rate_limited_until = None
        connection.email = grant.email
        connection.subject = grant.subject
        connection.refresh_ciphertext = grant.refresh_ciphertext
        db.delete(grant)
        db.commit()
        return connection

    def access_token(self, connection: GmailConnection) -> str:
        response = self._token({
            "grant_type": "refresh_token", "refresh_token": self._decrypt(connection.refresh_ciphertext),
        })
        replacement = response.get("refresh_token")
        if isinstance(replacement, str) and replacement:
            connection.refresh_ciphertext = self._cipher().encrypt(replacement.encode()).decode()
        return response["access_token"]

    def send(self, access_token: str, raw: str) -> GmailOutcome:
        try:
            response = self.http.post(SEND_URL, headers={"Authorization": f"Bearer {access_token}"}, json={"raw": raw})
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            return GmailOutcome("failed", "gmail_connection_failed", retryable=True)
        except httpx.HTTPError:
            return GmailOutcome("unknown", "gmail_response_lost")
        payload = _json(response)
        if response.is_success:
            identifier = payload.get("id")
            if isinstance(identifier, str) and 0 < len(identifier.strip()) <= 255:
                return GmailOutcome("accepted", provider_id=identifier.strip())
            return GmailOutcome("unknown", "gmail_confirmation_missing")
        status = response.status_code
        error = payload.get("error")
        reasons = error.get("errors", []) if isinstance(error, dict) else []
        limited = status == 429 or (status == 403 and isinstance(reasons, list) and any(
            isinstance(item, dict) and isinstance(item.get("reason"), str) and item["reason"] in RATE_LIMIT_REASONS
            for item in reasons
        ))
        if limited:
            return GmailOutcome("failed", f"gmail_http_{status}", retryable=True, retry_after=_retry_after(response))
        return GmailOutcome("failed" if 400 <= status < 500 and status != 408 else "unknown", f"gmail_http_{status}")
