# BUILD_STATE.md

## Current Module
- **Module 1**: Candidate Profile and Resume Intelligence (Completed, awaiting user approval)

## Completed Features
- FastAPI backend initialized (`backend/app/main.py`) with `/health` and `/api/v1` router.
- PostgreSQL + pgvector + SQLAlchemy 2.0 + Alembic configuration (`docker-compose.yml`, `alembic.ini`, `backend/alembic/versions/0001_module1_candidate_profile.py`).
- Secure JWT authentication (`pyjwt` + `bcrypt`) with `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, and `DELETE /api/v1/auth/me` (cascading personal data deletion).
- Database models for `User`, `CandidateProfile`, `Resume`, `ResumeVersion`, `Skill`, `Education`, `Experience`, `Project`, `Certification`, `CandidateEvidence`, and `JobPreference`.
- PyMuPDF PDF text extraction (`import pymupdf`) and SHA-256 duplicate resume detection (`backend/app/services/pdf_parser.py`).
- Structured LLM resume extraction interface and Gemini implementation (`backend/app/services/llm_extractor.py`).
- Embedding generation interface and Gemini `text-embedding-004` implementation (`backend/app/services/embedding_service.py`).
- Resume ingestion pipeline (`backend/app/services/resume_ingestion.py`) linking extracted claims to `CandidateEvidence` and distinguishing `verified`, `foundational`, and `unconfirmed` skills.
- Candidate profile & resume management APIs (`backend/app/api/v1/profile.py`, `backend/app/api/v1/resumes.py`).

## Pending Tasks
- Module 2: Job Discovery, Eligibility and Semantic Matching
- Module 3: Agentic Resume and Application Preparation
- Module 4: Application Automation and Tracking
- Module 5: Dashboard, Analytics and Deployment

## Tests
- `.\.venv\Scripts\python.exe -m pytest -v`: **7 passed in 10.34s** (`backend/tests/test_module1.py`):
  - `test_pdf_text_extraction_and_invalid_pdf`
  - `test_structured_output_validation`
  - `test_auth_and_personal_data_deletion`
  - `test_resume_upload_extraction_and_evidence`
  - `test_missing_information_does_not_invent_data`
  - `test_duplicate_resume_rejected`
  - `test_candidate_profile_and_skill_updates`

## Known Issues
- Live PostgreSQL + pgvector migration execution and live Gemini API calls require `.env` configuration (`DATABASE_URL`, `GEMINI_API_KEY`) and running `docker compose up -d`. Automated tests use SQLite in-memory and mock extractor/embedder services.
- On Windows inside restricted sandboxes, FastAPI `TestClient` / `asyncio` event loop initialization blocks on loopback socket creation; running `pytest` outside the sandbox (`BypassSandbox: true` or standard local PowerShell) passes cleanly.
