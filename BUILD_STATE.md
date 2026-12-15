# AI Job Application Agent build state

## Module 1 review

- Verified the original seven tests for PDF parsing, structured validation, missing fields, duplicate uploads, profile edits, authentication and account deletion using mocked Gemini services.
- Aligned the Python enums for skills, experience and evidence with the lowercase values in the original PostgreSQL migration.
- Updated the retired Gemini model defaults. Resume extraction uses `gemini-3.5-flash-lite` and embeddings use `gemini-embedding-001` with 768 dimensions. Update any existing `.env` overrides that still reference the retired models. [Gemini deprecation schedule](https://aistudio.google.com/docs/deprecations) · [Embedding dimensions](https://aistudio.google.com/docs/embeddings#control-embedding-size)
- The account and resume deletion endpoints remove database rows but leave uploaded PDF files on disk. Filenames can collide when two different resumes share a filename and version number. Resume deduplication checks the original file hashes, so an exact copy of a later version can slip through. The resume extraction prompt requests verbatim evidence, and the ingestion path does not validate every excerpt against the PDF. Existing tests do not measure extraction accuracy against live Gemini.

## Module 2 job discovery and matching

- Greenhouse and Lever adapters import jobs from configured public boards. Lever supports global and EU endpoints and follows pagination. The catalog records each source observation with its URL and first and last discovery timestamps. A posting becomes unavailable when it disappears from a successful, complete board refresh or a detail lookup returns 404 or 410. A failed or partial feed leaves previous availability intact. Explicit expiration dates are also supported. [Greenhouse Job Board API](https://docs.greenhouse.io/job-board) · [Lever Postings API](https://github.com/lever/postings-api)
- Shared board postings and private manual submissions use the same schema. Source posting IDs, canonical URLs or a normalized content hash identify duplicate vacancies. Candidates can review requirements and save private corrections for catalog jobs. Those copies inherit the public posting's availability. Account deletion removes private jobs and cached matching vectors through foreign-key cascades.
- Deterministic rules check education, graduation year, experience, mandatory skills, location preferences, work authorization and known vacancy closure. Experience duration counts overlapping periods once and only includes internships when the requirement allows them. Candidate-confirmed skills satisfy mandatory checks. Foundational skills and resume-only claims are flagged for review. The response includes explanations and evidence IDs where available.
- Relevance sorting groups eligible jobs ahead of uncertain jobs and ineligible jobs. Eligible and uncertain jobs can receive up to 60% of their score from cosine similarity and 40% from structured skills. Mandatory skills have twice the weight of preferred skills in that component. If one component is unavailable, scoring uses the other. Ineligible jobs receive no relevance score. The score measures job relevance and has no recruiter outcome calibration.
- Migration `0002_module2` adds `jobs`, `job_origins` and `candidate_match_embeddings`. Matching caches vectors by text and model. Current candidate facts and preferences drive matching, so old resume vectors from a different model are never mixed into the score.
- APScheduler runs discovery from a separate process with coalescing and a per-run overlap limit. PostgreSQL serializes updates for an individual board. Run one scheduler process with the same settings as the API. [APScheduler 3.x user guide](https://apscheduler.readthedocs.io/en/3.x/userguide.html)

## Run in Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -c "from secrets import token_hex; print(token_hex(32))"
docker compose up -d --wait db
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload
```

Paste the generated secret into `SECRET_KEY` in `.env`. Use `GEMINI_API_KEY` for resume extraction and semantic ranking. Structured job matching works without a Gemini key. Swagger UI is available at `http://localhost:8000/docs`.

If port 5432 is already in use, set `POSTGRES_HOST_PORT` to a free local port and update the port in `DATABASE_URL` to match.

Set `JOB_DISCOVERY_BOARDS` to the JSON array of boards whose terms permit the intended use. Each entry contains a `provider` (`greenhouse`, `lever` or `lever_eu`), a board `token` and a display `company`. The default board list is empty. For recurring runs, set `JOB_DISCOVERY_ENABLED=true` and optionally set `JOB_DISCOVERY_INTERVAL_MINUTES` (default 60, minimum 15).

```powershell
# Import configured boards once.
.\.venv\Scripts\python.exe -m backend.app.services.job_scheduler --once

# Start recurring discovery in a separate PowerShell window.
.\.venv\Scripts\python.exe -m backend.app.services.job_scheduler
```

| Method and path | Usage |
| --- | --- |
| `POST /api/v1/jobs` | Save a private job with its company, title and description. Include a URL and structured requirements when available. |
| `POST /api/v1/jobs/from-url` | Import a posting URL from a configured Greenhouse or Lever board. |
| `GET /api/v1/jobs` | Filter with `eligibility`, `location`, `posted_after` and `include_inactive`. Sort by `relevance`, `location`, `date` or `eligibility`, with `offset` and `limit` for pagination. |
| `GET /api/v1/jobs/{job_id}` | Inspect the normalized job and the authenticated candidate's match. |
| `PUT /api/v1/jobs/{job_id}/requirements` | Replace the requirements in the candidate's private copy. Submit the full set after reading the description. |

## Verification

- `python -m pytest -q --tb=short` passed all 35 tests, including seven Module 1 tests and all 19 cases in the [labelled eligibility fixture](backend/tests/data/module2_jobs.json). The ranking tests used synthetic embeddings to verify ordering, score weights, evidence links, cache invalidation and the exclusion of mandatory failures from semantic ranking.
- `python -m pip check` reported no broken dependencies. `python -m alembic upgrade head --sql` generated SQL through revision `0002_module2`.
- `python -m alembic upgrade head` and `python -m alembic current` verified both migrations on the project's PostgreSQL 16 container. A pgvector smoke test passed for repeated imports, vacancy closure, 768-dimensional vectors, ranking and account deletion cascades. It used a mocked job board and embedding provider and rolled back its fixture data.

## Known limitations

- Feed descriptions vary. The parser extracts explicit labels and simple mandatory statements. Unreviewed requirements leave a potentially suitable vacancy uncertain until the candidate reviews the posting. Unsupported URL-only sources need a pasted description. Manual jobs without a date or live source can have unknown availability.
- Matching uses common degree and skill aliases. Exact dates and candidate-confirmed information improve the decision. Work authorization accepts jurisdiction names or codes and simple statements such as `Authorized in India; not authorized in US`. Sponsorship, geographic remote restrictions, related fields and complex qualification alternatives need human review.
- For the configured catalog size, the API scores filtered matches in-process and caches embeddings. The first semantic ranking may require several provider calls. The synthetic fixture validates rule behavior and ranking logic. Live feed coverage and real-job ranking quality remain unevaluated.

## Module 3 application preparation

- The LangGraph workflow runs job analysis, eligibility verification, evidence retrieval, resume tailoring, application drafting, validation and human review. It reuses Module 2's eligibility rules, stops on a confirmed blocker and exposes uncertain checks during review. The SQL transaction saves the outcome, draft version and completed step history together. A provider outage gets one automatic retry. The refresh endpoint starts a new attempt with the current inputs. [LangGraph fault tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)
- Candidates can inspect their verified evidence, change the selection and ordering in each resume section, adjust description formatting, and control message highlights and greeting. Job analysis uses the saved requirements and identifies responsibilities and explicit cover-letter requests. Gemini returns a structured plan of evidence IDs and formatting options. Server templates render all factual text from the candidate's verified records. Without a Gemini key, the workflow uses deterministic evidence ranking and templates. [Gemini structured output](https://aistudio.google.com/docs/structured-output)
- Resume generation reuses the standard resume when its evidence selection and format already match. Otherwise it saves a tailored version and the corresponding standard reference. The comparison endpoint identifies added, removed and reordered evidence and shows a text diff. PyMuPDF renders downloadable, selectable text in a consistent A4 layout. [PyMuPDF Story](https://pymupdf.readthedocs.io/en/latest/classes/story-class.html)
- The API prepares an email, a cover letter when requested or detected, and form answers for supported fields. Blank values require candidate input. The account holder approves or rejects a specific version. Approvals and PDF downloads recheck current job eligibility and candidate evidence. Regenerating a draft clears its current approval and preserves previous versions.
- Migration `0003_module3` adds `application_preparations`, `preparation_versions` and `preparation_events`. An authenticated account only sees its own preparations. Account deletion cascades to preparation data.

### Run and try the workflow in PowerShell

Install the updated dependencies and run the migration before starting FastAPI:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload
```

Use a bearer token from `POST /api/v1/auth/login` and a job ID from Module 2. A candidate needs at least one verified resume entry. Use `PUT /api/v1/profile/preferences` to confirm an availability answer.

```powershell
$api = 'http://localhost:8000/api/v1'
$headers = @{ Authorization = "Bearer $token" }
$body = @{ job_id = $jobId; include_cover_letter = $true; form_fields = @('skills', 'availability') }
$draft = Invoke-RestMethod -Method Post -Uri "$api/preparations" -Headers $headers -ContentType 'application/json' -Body ($body | ConvertTo-Json)
$draft.latest_version.materials
```

| Method and path under `/api/v1` | Usage |
| --- | --- |
| `POST /preparations` | Prepare materials for a job. A repeat uses the existing preparation. |
| `GET /preparations`, `GET /preparations/{id}` | View preparation status, latest version and execution history. |
| `GET /preparations/{id}/evidence` | List verified facts available to use during editing. |
| `POST /preparations/{id}/refresh` | Run the workflow again. Optionally replace the cover-letter and form-field settings. |
| `PUT /preparations/{id}/draft` | Save edits by sending the `base_version`, updated `resume` plan and updated `message` plan. |
| `POST /preparations/{id}/review` | Send `version` and `decision` (`approve` or `reject`). Use `acknowledge_uncertainty` to approve a draft after reviewing uncertain checks. |
| `GET /preparations/{id}/versions`, `GET /preparations/{id}/versions/{number}` | Inspect immutable draft versions. |
| `GET /preparations/{id}/compare?from_version=0&to_version=1` | Compare a draft with its standard resume or compare two draft versions. |
| `GET /preparations/{id}/versions/{number}/resume.pdf` | Download a resume version whose evidence and eligibility checks are still current. |

### Verification

- `python -m pytest -q --tb=short` passed 44 tests, including nine Module 3 cases covering evidence retrieval, job analysis, draft editing and approval, PDF download, stale evidence, publication status, retry recovery and unsupported claims. Gemini request serialization and failure handling were exercised through a mocked HTTP transport.
- `python -m pip check` found no broken requirements. `python -m alembic upgrade head` and `python -m alembic current` verified revision `0003_module3` on PostgreSQL. An authenticated smoke test created and approved a draft, downloaded its PDF, checked deletion cascades and rolled back fixture data.
- Rendered and visually inspected both pages of a synthetic multipage resume. Live Gemini generation and ranking quality remain unevaluated.

### Limitations

- Factual text is templated. Edit the verified profile and refresh the preparation to change a factual statement. Applicant questions outside the supported contact, skill, experience, project, education, availability and work-authorization fields still require a manual answer.
- Job responsibility and cover-letter detection use recognizable headings and explicit requests. Confirm any other requirements against the original posting.
- A restart preserves committed drafts and review state. A refresh restarts an interrupted generation from its first step. Generation currently runs within an API request.

### Technical interview questions

1. Why does the model select evidence IDs instead of writing arbitrary qualifications?
2. How do version numbers and current-input validation protect approval and PDF export?
3. Which failures trigger a retry, and what state survives a process restart?

## Module 4 controlled submission and tracking

- The tracker maintains one application per candidate and vacancy, including the public and private copies of the same posting. The lifecycle records discovery, eligibility, candidate shortlisting, preparation, delivery approval, submission attempts and candidate-reported recruitment outcomes. The audit log records each transition and its source. A status correction preserves the original submission timestamp and reference.
- A delivery draft copies the approved Module 3 resume into an immutable PDF snapshot. The preview shows the sender, recipient, subject, body, form answers and attachment metadata. The Gmail message uses those exact PDF bytes and includes a text attachment when a cover letter exists. The candidate separately approves that delivery draft ID and explicitly requests a send. The submission gate rechecks the preparation version, current eligibility and sender. [Gmail MIME and sending](https://developers.google.com/workspace/gmail/api/guides/sending)
- Gmail OAuth uses one-time state, PKCE and an authenticated confirmation step that shows the Google-verified sender address. The refresh token is encrypted at rest. Access tokens live only for the request. The Gmail permission is `gmail.send`, with `openid email` for account identity. Disconnecting deletes the local connection, and account deletion cascades to the connection and application data. [OAuth web server flow](https://developers.google.com/identity/protocols/oauth2/web-server) · [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) · [Fernet](https://cryptography.io/en/latest/fernet/)
- Before Gmail is called, PostgreSQL records an attempt under the application row lock with its idempotency key and stable email Message-ID. A repeat with the same key returns the recorded state. A new key cannot send while the prior attempt is in progress, its outcome is unknown, or a submission is already confirmed. Gmail confirmation requires a successful API response with a provider message ID.
- The candidate can explicitly retry a definitive rate-limit rejection or a failed connection, up to three attempts per vacancy. The tracker applies backoff and respects the provider's `Retry-After` time. Gmail rate-limit responses also pause other sends through the connected mailbox. Lost responses and server errors are treated as uncertain. After checking Sent, a candidate can record confirmation with a reference through the manual reconciliation endpoint. [Gmail error handling](https://developers.google.com/workspace/gmail/api/guides/handle-errors)
- Portals use the saved job application link, prepared form answers and approved resume. After applying on the portal, the candidate records the confirmation reference and can supply the actual submission time. Greenhouse and Lever submission endpoints require employer authorization. The project currently has no employer credentials for those endpoints. [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html#submit-an-application) · [Lever Postings API](https://github.com/lever/postings-api#apply-to-a-job-posting)
- Follow-ups are in-app reminders. The due feed displays them as soon as their scheduled time passes. The optional APScheduler worker persists the due state and clears expired OAuth grants. Recruitment replies and status changes are entered manually.

### Run and connect Gmail in PowerShell

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --no-access-log
```

For Gmail, enable the Gmail API and create a Google OAuth web application client. If the consent screen is in testing mode, add the Google account as a test user. Register the exact redirect URI from `GMAIL_REDIRECT_URI`. The local example is `http://localhost:8000/api/v1/gmail/callback`. In `.env`, set `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET` and a separate `GMAIL_TOKEN_ENCRYPTION_KEY`. Generate that key locally in PowerShell.

```powershell
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Call `POST /api/v1/gmail/connect` with your app bearer token, then open its `authorization_url` in a browser. After Google consent, post the callback's `email` and `connection_code` JSON to `POST /api/v1/gmail/confirm` with the same app bearer token. `GET /api/v1/gmail` shows the connected sender. `DELETE /api/v1/gmail` disconnects it locally. Google Account settings control consent revocation at Google. Use HTTPS outside local development, and keep callback query strings out of access logs.

The API paths below are relative to `/api/v1/applications`. Use a job ID from Module 2 and a preparation approved in Module 3.

| Method and path | Usage |
| --- | --- |
| `POST /` | Start tracking a `job_id`, or retrieve its existing tracking record. The route is `/api/v1/applications`. |
| `GET /`, `GET /{id}` | List or inspect tracked applications. The list accepts a `status` filter. |
| `POST /{id}/shortlist` | Record the candidate's shortlist decision after checking eligibility. |
| `POST /{id}/drafts` | Create a preview using `preparation_id` and `channel` (`gmail` or `manual`). Gmail also needs a single `recipient`. |
| `GET /{id}/drafts/{draft_id}/resume.pdf` | Download the exact PDF from the preview. |
| `POST /{id}/approve` | Approve a specific `draft_id` after inspecting the preview. |
| `POST /{id}/submit` | Send an approved Gmail `draft_id`. Include an `Idempotency-Key` header. Repeat the same key after a client timeout. A deliberate retry of a definitive transient failure needs a new key and must wait until the recorded retry time. |
| `POST /{id}/confirm-submission` | Record a confirmed portal submission or reconcile an uncertain Gmail send using `draft_id`, `confirmation` and optional `occurred_at`. |
| `PATCH /{id}/outcome` | Record or correct a post-submission recruitment status with a `note`. |
| `GET /{id}/attempts`, `GET /{id}/audit` | Inspect provider attempts and the application's event history. |
| `PUT /{id}/reminder` | Schedule a `remind_at` timestamp with a UTC offset and a `note`. |
| `GET /reminders`, `GET /{id}/reminder`, `DELETE /{id}/reminder` | List due reminders, inspect one, or dismiss it. |

```powershell
# Optional worker. Use --once for a single pass.
.\.venv\Scripts\python.exe -m backend.app.services.follow_up
```

### Verification

- `python -m pytest -q --tb=short` passed 55 tests, including 11 Module 4 cases covering OAuth, approval, exact PDF and cover letter attachments, idempotency, retries, uncertain results, manual confirmation, audit events and reminders.
- `python -m alembic upgrade head`, `python -m alembic current` and `python -m alembic check` verified migration `0004_module4` against PostgreSQL. A concurrent API smoke test verified that two overlapping requests produced one call to mocked Gmail. It also verified the account deletion cascades and removed the synthetic fixture account.
- `python -m pip check` found no broken requirements. Gmail authorization and sending were exercised through mocked Google endpoints. Live Google consent and Gmail sending still require verification with configured credentials.

### Limitations

- An accepted Gmail API response confirms provider acceptance. Delivery and employer responses require separate evidence. For an uncertain Gmail attempt, check Sent against the sender, recipient and recorded Message-ID before confirming it manually.
- Cross-source duplicates rely on the Module 2 vacancy identity, so unrelated URLs for the same posting may need candidate review. Reminders appear in the app. Public OAuth use is subject to Google's verification requirements for the sending scope.

### Technical interview questions

1. How does a committed attempt record prevent duplicate sends across concurrent API workers?
2. Which Gmail failures can be retried, and why does a lost response need reconciliation?
3. How does OAuth confirmation bind the approved sender to the candidate's account?

## Module 5 dashboard, analytics and deployment

- React, TypeScript and Vite deliver the candidate workspace, job discovery, recommended jobs, eligibility details, resume edits and comparison, delivery approval queue, tracking board, calendar and analytics. The frontend uses the existing authenticated APIs and can run behind the same origin in Docker.
- Analytics count recorded facts by UTC window. Vacancy counts deduplicate candidate overrides. Submission conversion rates use confirmed applications as their denominators. The calendar exposes owned interview dates and due follow-ups. Recruiter replies and candidate shortlisting are tracked independently.
- Migration `0005_module5` adds interview dates, worker health and transactional PDF storage. Only the owner can download the original upload. Account deletion drops this data and cleans up files from the configured legacy upload directory. With Gemini disabled, labeled resume fields are extracted locally for candidate review.
- Requests use signed, expiring tokens, stricter auth rate limits and structured logs. The worker records discovery and follow-up results. Compose builds one application image and applies migrations before the API and worker start. GitHub Actions checks migrations, backend tests, frontend build and the two browser workflows.
- The [README](README.md) contains architecture, setup, screenshots and a fictional demo. The [evaluation report](docs/evaluation.md) documents the fixture results and their limits. [Deployment notes](docs/deployment.md) describe HTTPS, environment settings, backup and OAuth configuration.

### Verification

- `python -m pytest -q --tb=short` passed 59 backend tests. The Vite production build and both Chromium scenarios passed. The desktop scenario covers PDF upload and confirmation, candidate shortlisting, draft editing, approval, exact delivery PDF download, simulated portal confirmation, interview and follow-up scheduling, and analytics. The mobile scenario checks navigation and horizontal overflow.
- `docker compose config --quiet` validated the Compose file. `alembic upgrade head --sql` generated PostgreSQL SQL through `0005_module5`. An isolated PostgreSQL 18 instance applied the new migration and passed authenticated analytics, byte-exact PDF upload and deletion, and worker status checks. Its temporary baseline used arrays for the existing vector columns.
- Docker Desktop's system drive reached zero free space during the image build. The Compose stack did not reach readiness and the Docker pgvector service timed out. Live Google and job-board integrations were outside the final test's synthetic workflow.

### Technical interview questions

1. Why do the response and interview conversion denominators use confirmed submissions?
2. How does the dashboard preserve the distinction between candidate shortlisting and a recruiter response?
3. How do the migration service and worker heartbeat make the deployment easier to verify?

Recommended commit message `feat(module-5): ship candidate dashboard, analytics and deployment`.
