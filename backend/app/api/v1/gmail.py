from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import delete, select

from backend.app.api.v1.jobs import DbDep, UserDep
from backend.app.core.config import get_settings
from backend.app.models.applications import GmailConnection, GmailGrant
from backend.app.models.candidate import User
from backend.app.schemas.applications import GmailConfirm, GmailConnectionRead, GmailConnectRead, GmailGrantRead, GrantCode
from backend.app.services.gmail import GmailAuthorizationError, GmailClient, GmailConfigurationError

router = APIRouter(prefix="/gmail", tags=["Gmail authorization"])


def get_gmail_client() -> Iterator[GmailClient]:
    with httpx.Client(timeout=15, follow_redirects=False) as http:
        yield GmailClient(http, get_settings())


GmailDep = Annotated[GmailClient, Depends(get_gmail_client)]


@contextmanager
def gmail_errors():
    try:
        yield
    except GmailConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except GmailAuthorizationError as exc:
        raise HTTPException(409, str(exc), headers={"Cache-Control": "no-store"}) from exc


@router.get("", response_model=GmailConnectionRead)
def get_connection(user: UserDep, db: DbDep) -> GmailConnectionRead:
    connection = db.get(GmailConnection, user.id)
    return GmailConnectionRead(email=connection.email if connection else None)


@router.post("/connect", response_model=GmailConnectRead)
def start_connection(user: UserDep, db: DbDep, gmail: GmailDep, response: Response) -> GmailConnectRead:
    response.headers["Cache-Control"] = "no-store"
    with gmail_errors():
        return GmailConnectRead(authorization_url=gmail.begin(db, user.id))


@router.get("/callback", response_model=GmailGrantRead)
def google_callback(state: GrantCode, db: DbDep, gmail: GmailDep, response: Response,
                    code: Annotated[str | None, Query(max_length=2048)] = None,
                    error: Annotated[str | None, Query(max_length=100)] = None) -> GmailGrantRead:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    with gmail_errors():
        return gmail.callback(db, state, code if not error else None)


@router.post("/confirm", response_model=GmailConnectionRead)
def confirm_connection(payload: GmailConfirm, user: UserDep, db: DbDep, gmail: GmailDep) -> GmailConnectionRead:
    with gmail_errors():
        return GmailConnectionRead(email=gmail.confirm(db, user.id, payload).email)


@router.delete("", status_code=204)
def disconnect(user: UserDep, db: DbDep) -> Response:
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    db.execute(delete(GmailGrant).where(GmailGrant.user_id == user.id))
    db.execute(delete(GmailConnection).where(GmailConnection.user_id == user.id))
    db.commit()
    return Response(status_code=204)
