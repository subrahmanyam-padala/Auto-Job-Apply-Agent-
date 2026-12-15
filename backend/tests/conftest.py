from collections.abc import Generator
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.deps import get_embedding_service, get_resume_extractor
from backend.app.core.config import get_settings
from backend.app.db.base import Base
from backend.app.db.session import get_db
from backend.app.main import app
from backend.app.schemas.extraction import (
    ExtractedContact,
    ExtractedEducation,
    ExtractedExperience,
    ExtractedProject,
    ExtractedResumeData,
    ExtractedSkill,
)
from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.llm_extractor import ResumeExtractor


class MockResumeExtractor(ResumeExtractor):
    def extract(self, resume_text: str) -> ExtractedResumeData:
        if "MINIMAL_RESUME" in resume_text:
            return ExtractedResumeData(
                contact=ExtractedContact(full_name="Jane Minimal"),
            )
        return ExtractedResumeData(
            contact=ExtractedContact(
                full_name="Aarav Sharma",
                email="aarav@example.com",
                phone="+91-9876543210",
                location="Bengaluru, India",
            ),
            summary="Backend engineer specializing in Python and FastAPI.",
            graduation_year=2024,
            education=[
                ExtractedEducation(
                    institution="NIT Surathkal",
                    degree="B.Tech",
                    field_of_study="Computer Science",
                    start_year=2020,
                    end_year=2024,
                    gpa="8.9/10",
                    evidence_excerpt="B.Tech in Computer Science, NIT Surathkal (2020-2024)",
                )
            ],
            skills=[
                ExtractedSkill(
                    name="Python",
                    category="Programming",
                    proficiency_hint="verified",
                    evidence_excerpt="Built microservices in Python and FastAPI",
                ),
                ExtractedSkill(
                    name="Docker",
                    category="DevOps",
                    proficiency_hint="foundational",
                    evidence_excerpt="Coursework & lab projects with Docker",
                ),
            ],
            internships=[
                ExtractedExperience(
                    company="Acme Cloud",
                    role="Backend Intern",
                    experience_type="internship",
                    start_date="2023-05-01",
                    end_date="2023-07-31",
                    description="Built FastAPI endpoints.",
                    evidence_excerpt="Backend Intern at Acme Cloud",
                )
            ],
            projects=[
                ExtractedProject(
                    title="Semantic Job Matcher",
                    description="RAG-based job matching prototype.",
                    technologies=["Python", "pgvector"],
                    evidence_excerpt="Semantic Job Matcher using pgvector",
                )
            ],
            preferred_job_roles=["Backend Engineer"],
            preferred_locations=["Bengaluru", "Remote"],
            availability="Immediate",
        )


class MockEmbeddingService(EmbeddingService):
    def embed_text(self, text: str) -> list[float]:
        return [0.01] * 768


def make_pdf_bytes(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    settings = get_settings()
    monkeypatch.setattr(settings, "AUTH_REQUESTS_PER_MINUTE", 1000)
    monkeypatch.setattr(settings, "API_REQUESTS_PER_MINUTE", 4000)
    original_upload_dir = settings.UPLOAD_DIR
    settings.UPLOAD_DIR = str(tmp_path / "uploads")

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_resume_extractor] = lambda: MockResumeExtractor()
    app.dependency_overrides[get_embedding_service] = lambda: MockEmbeddingService()

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    settings.UPLOAD_DIR = original_upload_dir
