# BUILD_STATE.md

## Current Module
- **Module 1**: Candidate Profile and Resume Intelligence (Completed, awaiting user approval)

## Completed Features
- FastAPI backend initialized (`backend/app/main.py`) with `/health` and `/api/v1` router.
- PostgreSQL + pgvector + SQLAlchemy 2.0 + Alembic configuration (`docker-compose.yml`, `alembic.ini`, `backend/alembic/`).
- Secure JWT authentication (`pyjwt` + `bcrypt`) with `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, and `DELETE /api/v1/auth/me` (cascading personal data deletion).
- Database models for `User`, `CandidateProfile`, `Resume`, `ResumeVersion`, `Skill`, `Education`, `Experience`, `Project`, `Certification`, `CandidateEvidence`, and `JobPreference`.
- PyMuPDF PDF text extraction and SHA-256 duplicate resume detection (`backend/app/services/pdf_parser.py`).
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
- `backend/tests/test_module1.py`: Covers PDF extraction, structured output validation, auth & data deletion, resume upload + evidence, missing info handling, duplicate resume rejection, and profile/skill updates.

## Known Issues
- Live PostgreSQL + pgvector migration execution and live Gemini API calls require `.env` configuration (`DATABASE_URL`, `GEMINI_API_KEY`) and running `docker compose up -d`. Automated tests use SQLite in-memory and mock extractor/embedder services.
