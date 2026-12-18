# ApplyLedger

ApplyLedger helps candidates find eligible vacancies, prepare applications from verified evidence, and track what happened after applying. It brings the job search into one workspace and keeps application approval with the candidate.

## Demo

The demo uses a fictional candidate and private sample vacancies. The recorded workflow shows a PDF upload, job eligibility checks, resume approval, a simulated portal confirmation, and the resulting dashboard. Its recruitment events are test fixtures.

[Watch the demo](docs/demo/application-workflow.webm)

![ApplyLedger overview with search activity, recruitment outcomes and recommended jobs](docs/demo/overview.png)

![Vacancy details with eligibility checks and a required-skills breakdown](docs/demo/job-match.png)

## What you can do

- Upload and version PDF resumes, then review candidate details and verify the facts used in applications.
- Import permitted Greenhouse and Lever listings or paste a vacancy. Filter results by eligibility, location and date.
- Inspect mandatory requirements, preferred skills and the evidence behind each match. Semantic relevance cannot override a failed mandatory requirement.
- Prepare an evidence-backed resume, email, cover letter and supported form answers. Compare versions and approve a specific resume.
- Preview the exact delivery draft before sending it through a connected Gmail account. For other portals, use the official application link and record the confirmation yourself.
- Track submissions, outcomes, interviews and follow-ups. Inspect the application history and review cohort-based analytics.

## Architecture

```mermaid
flowchart LR
    Candidate --> UI["React · TypeScript · Vite"]
    UI --> API["FastAPI · authenticated REST API"]
    API --> PG[("PostgreSQL · pgvector")]
    API --> Workflow["LangGraph · application preparation"]
    Workflow --> Gemini["Optional Gemini API"]
    API --> Gmail["Gmail API · approved delivery"]
    Worker["APScheduler · discovery and follow-ups"] --> PG
    Worker --> Boards["Configured Greenhouse / Lever boards"]
```

The Vite build is served by FastAPI in production. Docker Compose runs the API, PostgreSQL, an Alembic migration job and a separate scheduler. The scheduler records its last result and heartbeat in the database.

### Data model

| Area | Records and ownership |
| --- | --- |
| Profile and evidence | Users own candidate profiles, skills, education, experience, projects, certifications, preferences, resumes and resume versions. Evidence can link to resume text or candidate confirmation. |
| Discovery | A normalized vacancy can have several source observations. Manual jobs and reviewed overrides belong to one candidate. |
| Preparation | A preparation belongs to a candidate and vacancy. It stores immutable resume versions and workflow events. |
| Delivery and recruitment | A tracked application owns delivery previews, the exact resume PDF used for delivery, submission attempts, audit events and a follow-up reminder. |
| Operations | Gmail connections belong to an account. Pending OAuth grants expire. Worker status records track the last discovery and follow-up runs. |

### Matching and preparation

Eligibility is deterministic. The checks cover education, graduation year, experience, required skills, location preferences, work authorization and known closure. Missing evidence is marked uncertain when the check cannot be decided. The ranker groups eligible jobs first. When both components exist, relevance is 60% cosine similarity and 40% structured skill coverage. Mandatory skills are weighted twice as heavily as preferred skills. Relevance measures fit within the application.

```mermaid
flowchart LR
    A["Analyze job"] --> B["Recheck eligibility"]
    B -->|Blocked| Stop["Record reason"]
    B -->|Eligible or uncertain| C["Retrieve verified evidence"]
    C --> D["Select resume facts"]
    D --> E["Render application materials"]
    E --> F["Validate against current evidence"]
    F --> G["Candidate review and version approval"]
```

Gemini can choose evidence IDs and phrasing options. Server templates render factual text from verified records. Without a Gemini key, the app extracts explicit labeled resume fields and uses deterministic ranking and templates. Strong resume facts still require candidate verification.

### Submission and analytics

The candidate approves the resume version and then the delivery preview. The Gmail attempt is committed before the provider call. A successful Gmail response must include a message ID before the tracker records submission. Definitive transient failures have bounded, candidate-initiated retries. Ambiguous attempts require reconciliation. A portal submission requires a candidate-reported confirmation.

Analytics use UTC date windows. Discovery metrics count distinct visible vacancies discovered during the window. Eligibility is assessed using the current profile. Response and interview conversion rates divide distinct applications with the recorded result by confirmed submissions during the same window. Candidate shortlisting is recorded separately. Empty denominators appear as unavailable. Group-by-source uses the earliest known source observation for each submitted vacancy.

## Run locally with Docker Compose

Open PowerShell in the repository root. Copy the environment template on first use and generate a signing key in your terminal session. Keep the key stable for an ongoing installation.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
$env:SECRET_KEY = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
docker compose up --build -d --wait
docker compose exec app python -m backend.app.demo
```

Open [the dashboard](http://localhost:8000/) and sign in using the email printed by the demo command and the password you chose. You can also register with an empty workspace. Compose waits for the database and migrations before starting the API and scheduler. If localhost port 5432 is occupied, set `POSTGRES_HOST_PORT=55432` in `.env`. If port 8000 is occupied, set `APP_HOST_PORT` and update the Gmail callback URI to match.

If the dashboard fails to start, run `docker compose ps -a` to see which service exited and `docker compose logs db migrate app` to check for database, migration, or API errors. Once the API starts, open [the readiness endpoint](http://localhost:8000/ready) to check its database connection. Use your configured `APP_HOST_PORT` if you changed it.

For a hot-reload frontend, start a local FastAPI process and run Vite in a separate terminal. Match `DATABASE_URL` to the published PostgreSQL port.

```powershell
# Backend terminal, from the repository root
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
docker compose up -d db
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --no-access-log

# Frontend terminal, from the repository root
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

To configure Gmail, job source boards or a production deployment, see the [deployment notes](docs/deployment.md) and [build state](BUILD_STATE.md).

## Security and privacy

The API validates expiring JWTs and scopes profile, draft, delivery and analytics requests to the authenticated candidate. Login and registration have a stricter rate limit than general API calls. Logs include route templates, status, duration and request ID. The Gmail refresh token is encrypted with a dedicated key, and OAuth uses short-lived one-time state, PKCE and account confirmation.

New resume PDFs and delivery snapshots are stored in PostgreSQL. Account deletion cascades through profile, drafts, tracking and OAuth data. The application also removes files from its configured legacy per-user upload directory. Database backups, Gmail Sent and third-party recruitment portals have separate retention controls.

## API and tests

[Swagger UI](http://localhost:8000/docs) lists the REST endpoints. Use the token from JSON login at `POST /api/v1/auth/login` in an `Authorization: Bearer ...` header.

| Workflow | API |
| --- | --- |
| Profile and resumes | `/api/v1/profile`, `/api/v1/resumes` |
| Discovery and review | `/api/v1/jobs`, `/api/v1/jobs/{id}/requirements` |
| Draft preparation and comparison | `/api/v1/preparations` |
| Approved delivery and tracking | `/api/v1/applications`, `/api/v1/gmail` |
| Reporting and operations | `/api/v1/analytics`, `/api/v1/calendar`, `/api/v1/background` |

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m backend.tests.evaluate_module5
.\.venv\Scripts\python.exe -m alembic check
Set-Location frontend
npm.cmd ci
npm.cmd run build
$env:PLAYWRIGHT_BROWSERS_PATH = (Join-Path $PWD '.browsers')
npx.cmd playwright install chromium
npm.cmd run test:e2e
```

See [evaluation results and limitations](docs/evaluation.md). GitHub Actions checks backend tests, migration drift, the frontend build and browser workflows. Paid services and external messaging providers use test doubles in automated tests.

## Known limitations

- Offline extraction handles labeled text PDFs. Scanned documents need OCR, and real-world Gemini extraction and ranking quality require a representative evaluation dataset.
- The dashboard prepares supported form answers. Bespoke employer questions and application portals still need candidate input. Live Gmail use requires a Google OAuth client and consent.
- The shipped API rate limiter is per process. Run one API worker with this limiter or configure a shared gateway limit for a multi-worker deployment.
- Internal follow-ups appear in the dashboard. Recruitment status changes and ambiguous Gmail confirmation are recorded by the candidate.
