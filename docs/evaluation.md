# Evaluation results

The fixtures are fictional and checked into the repository. The results measure the behavior of the implemented rules and offline pipeline on those inputs.

| Measurement | Result | Inputs and method |
| --- | ---: | --- |
| Offline résumé extraction | 20 of 20 fields | Five labeled text PDFs generated from the [Module 5 fixture](../backend/tests/data/module5_evaluation.json). Score exact matches for labeled expected values, including missing skills and invalid email. |
| Eligibility classification | 19 of 19 decisions | Compare all cases in the [Module 2 fixture](../backend/tests/data/module2_jobs.json) with their labeled eligible, uncertain and ineligible outcomes. |
| Job-ranking relevance | nDCG@3 of 1.000 | One four-vacancy candidate scenario with graded relevance judgments. The evaluation measures the structured relevance path. A separate test uses synthetic vectors to exercise semantic ranking. |
| Unsupported claims | 5 of 5 decisions | The validator accepts a supported evidence selection and rejects unknown, misplaced, duplicated or unselected evidence. The regression suite separately rejects a fabricated performance metric in rendered text. |
| Duplicate submission prevention | One provider call for overlapping requests | The PostgreSQL concurrency smoke test uses a mock Gmail provider. A replay returns the in-progress status and another request key is blocked. Unit tests also cover post-acceptance replay and rate-limit retries. |
| Offline workflow reliability | 20 of 20 runs reached review | Repeat the deterministic LangGraph workflow on a verified fictional profile. Tests also exercise missing evidence, stale versions, provider failure, controlled retry and manual confirmation. |
| Offline workflow latency | p50 34.05 ms, p95 59.85 ms | Twenty in-process calls from one Windows evaluation run. Timing excludes HTTP, database, PDF rendering and paid providers. |

Reproduce the fixture evaluation in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m backend.tests.evaluate_module5
```

The text PDFs contain explicit labels and cover a small range of layouts. Scans, multicolumn documents and multilingual extraction need a broader corpus. Ranking judgments cover one candidate, so the score has limited generalizability. Live Gemini accuracy, live Gmail outcomes and production latency remain unmeasured. The demo's interview, reminder and submission are simulated events.

The desktop Chromium test uploaded a PDF, verified a skill, edited and approved a draft, downloaded the exact delivery PDF, recorded a fictional portal confirmation, scheduled an interview and follow-up, and checked analytics. The mobile test verified navigation at 390 px. A separate isolated PostgreSQL 18 smoke test verified the new schema and storage paths using arrays for the existing vector columns.
