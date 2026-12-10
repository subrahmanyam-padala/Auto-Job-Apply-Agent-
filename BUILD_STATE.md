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

## Next module

Module 3 covers agentic resume and application preparation. Awaiting user approval.

Recommended commit message `feat(module-2): add job discovery, eligibility and semantic ranking`.

## Technical interview questions

1. How do you keep a failed or partial feed refresh from expiring active jobs?
2. How do you prevent a high semantic score from overriding a missing mandatory skill?
3. What makes an eligibility result uncertain, and how does candidate evidence change the decision?
