from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt import InvalidTokenError
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.security import decode_access_token
from backend.app.db.session import get_db
from backend.app.models.candidate import User
from backend.app.services.embedding_service import EmbeddingService, GeminiEmbeddingService
from backend.app.services.llm_extractor import GeminiResumeExtractor, LabelledResumeExtractor, ResumeExtractor

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_access_token(token)
        user_id: str | None = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except InvalidTokenError as exc:
        raise credentials_exception from exc

    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if user is None:
        raise credentials_exception
    return user


def get_resume_extractor() -> ResumeExtractor:
    return GeminiResumeExtractor() if get_settings().GEMINI_API_KEY else LabelledResumeExtractor()


def get_embedding_service() -> EmbeddingService | None:
    return GeminiEmbeddingService() if get_settings().GEMINI_API_KEY else None
