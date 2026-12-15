from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
import httpx
from google.genai.errors import APIError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.deps import (
    get_current_user,
    get_embedding_service,
    get_resume_extractor,
)
from backend.app.core.config import get_settings
from backend.app.db.session import get_db
from backend.app.models.candidate import CandidateEvidence, EvidenceSourceType, Resume, ResumeVersion, User
from backend.app.schemas.candidate import ResumeRead
from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.llm_extractor import ResumeExtractor
from backend.app.services.legacy_resumes import legacy_resume_path
from backend.app.services.resume_ingestion import DuplicateResumeError, ingest_resume

router = APIRouter(prefix="/resumes", tags=["resumes"])


@router.post("/upload", response_model=ResumeRead, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    resume_id: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    extractor: ResumeExtractor = Depends(get_resume_extractor),
    embedder: EmbeddingService | None = Depends(get_embedding_service),
) -> Resume:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files are supported.",
        )

    max_bytes = get_settings().MAX_RESUME_SIZE_MB * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds {get_settings().MAX_RESUME_SIZE_MB} MB limit.",
        )

    try:
        resume, _, _ = ingest_resume(
            db=db,
            user_id=current_user.id,
            filename=file.filename.replace("\\", "/").rsplit("/", 1)[-1][:255],
            file_bytes=content,
            extractor=extractor,
            embedder=embedder,
            title=title,
            resume_id=resume_id,
        )
    except DuplicateResumeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except (APIError, httpx.HTTPError) as exc:
        raise HTTPException(502, "The resume extraction provider is unavailable.") from exc

    return resume


@router.get("/{resume_id}/versions/{number}/pdf")
def get_uploaded_pdf(
    resume_id: str, number: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
) -> Response:
    version = db.scalar(select(ResumeVersion).join(Resume).where(
        Resume.id == resume_id, Resume.user_id == current_user.id, ResumeVersion.version_number == number,
    ).limit(1))
    if version is None:
        raise HTTPException(404, "Resume version not found.")
    content = version.pdf_content
    if content is None:
        path = legacy_resume_path(current_user.id, version.file_path)
        if path is None or not path.is_file():
            raise HTTPException(404, "Resume PDF is unavailable.")
        content = path.read_bytes()
    return Response(content, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="uploaded-resume-v{number}.pdf"',
        "Cache-Control": "private, no-store",
    })


@router.get("", response_model=list[ResumeRead])
def list_resumes(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Resume]:
    return (
        db.query(Resume)
        .filter(Resume.user_id == current_user.id)
        .order_by(Resume.created_at.desc())
        .all()
    )


@router.get("/{resume_id}", response_model=ResumeRead)
def get_resume(
    resume_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Resume:
    resume = (
        db.query(Resume)
        .filter(Resume.id == resume_id, Resume.user_id == current_user.id)
        .first()
    )
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
    return resume


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(
    resume_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    db.execute(select(User.id).where(User.id == current_user.id).with_for_update())
    resume = (
        db.query(Resume)
        .filter(Resume.id == resume_id, Resume.user_id == current_user.id)
        .first()
    )
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
    for version in resume.versions:
        path = legacy_resume_path(current_user.id, version.file_path)
        if path and not db.scalar(select(ResumeVersion.id).join(Resume).where(
            Resume.user_id == current_user.id, Resume.id != resume.id,
            ResumeVersion.file_path == version.file_path,
        ).limit(1)):
            path.unlink(missing_ok=True)
    db.query(CandidateEvidence).filter(
        CandidateEvidence.resume_version_id.in_([version.id for version in resume.versions]),
        CandidateEvidence.source_type == EvidenceSourceType.RESUME_SECTION,
    ).delete(synchronize_session=False)
    db.delete(resume)
    db.commit()
