import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import HttpUrl

from backend.app.schemas.jobs import JobBoard, JobContent
from backend.app.services.job_normalization import plain_description, workplace_type

GREENHOUSE_HOSTS = {"job-boards.greenhouse.io", "boards.greenhouse.io", "boards.eu.greenhouse.io",
                    "job-boards.eu.greenhouse.io"}
LEVER_HOSTS = {"jobs.lever.co": "lever", "jobs.eu.lever.co": "lever_eu"}
LEVER_ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
GREENHOUSE_ID = re.compile(r"[0-9]{1,30}")


class JobSourceError(Exception):
    """The source could not supply a complete, valid response."""


@dataclass(frozen=True)
class SourceJob:
    external_id: str
    source_url: str
    content: JobContent


class JobSource(Protocol):
    def list_jobs(self, board: JobBoard) -> list[SourceJob]: ...

    def get_job(self, board: JobBoard, external_id: str) -> SourceJob | None: ...


def posting_reference(url: str) -> tuple[str, str] | None:
    parts = urlsplit(url)
    path = parts.path.strip("/").split("/")
    if parts.scheme != "https" or parts.username or parts.password or parts.port not in {None, 443}:
        return None
    if parts.hostname in GREENHOUSE_HOSTS and (
        len(path) == 3 and path[1] == "jobs" and GREENHOUSE_ID.fullmatch(path[2])
    ):
        return f"greenhouse:{path[0]}", path[2]
    provider = LEVER_HOSTS.get(parts.hostname)
    if provider and len(path) in {2, 3} and (len(path) == 2 or path[2] == "apply") and LEVER_ID.fullmatch(path[1]):
        return f"{provider}:{path[0]}", path[1].lower()
    return None


def _date(value: str | int | None) -> date | None:
    try:
        if isinstance(value, str):
            return date.fromisoformat(value[:10])
        if isinstance(value, int) and not isinstance(value, bool):
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc).date()
    except (ValueError, OSError, OverflowError):
        pass
    return None


def _http_url(value: str | None) -> HttpUrl | None:
    if value is None:
        return None
    url = HttpUrl(value)
    if url.username or url.password:
        raise ValueError("Posting links must not include credentials.")
    return url


def _fetch(client: httpx.Client, url: str, params: dict | None = None, *, detail: bool = False):
    try:
        response = client.get(url, params=params, follow_redirects=False)
        if detail and response.status_code in {404, 410}:
            return None
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise JobSourceError("The job board request failed.") from exc


class GreenhouseSource:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def list_jobs(self, board: JobBoard) -> list[SourceJob]:
        payload = _fetch(self.client, f"https://boards-api.greenhouse.io/v1/boards/{board.token}/jobs",
                         {"content": "true"})
        try:
            rows = payload["jobs"]
            total = payload.get("meta", {}).get("total")
            if not isinstance(rows, list) or (total is not None and total != len(rows)):
                raise ValueError("Incomplete Greenhouse board.")
            jobs = [self._normalize(board, row) for row in rows if row.get("internal_job_id", True) is not None]
            if len({job.external_id for job in jobs}) != len(jobs):
                raise ValueError("Repeated Greenhouse posting ID.")
            return jobs
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise JobSourceError("The Greenhouse board returned invalid postings.") from exc

    def get_job(self, board: JobBoard, external_id: str) -> SourceJob | None:
        if not GREENHOUSE_ID.fullmatch(external_id):
            raise JobSourceError("Invalid Greenhouse posting ID.")
        payload = _fetch(self.client, f"https://boards-api.greenhouse.io/v1/boards/{board.token}/jobs/{external_id}",
                         detail=True)
        if payload is None:
            return None
        try:
            if payload.get("internal_job_id", True) is None:
                return None
            job = self._normalize(board, payload)
            if job.external_id != external_id:
                raise ValueError("Unexpected Greenhouse posting ID.")
            return job
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise JobSourceError("Greenhouse returned an invalid posting.") from exc

    @staticmethod
    def _normalize(board: JobBoard, row: dict) -> SourceJob:
        external_id = str(row["id"])
        if not GREENHOUSE_ID.fullmatch(external_id):
            raise ValueError("Invalid Greenhouse posting ID.")
        url = _http_url(row["absolute_url"])
        if url is None:
            raise ValueError("Greenhouse posting is missing its URL.")
        location = (row.get("location") or {}).get("name") or None
        metadata = {str(item["name"]).casefold(): item.get("value") for item in row.get("metadata") or []}
        commitment = metadata.get("employment type")
        workplace = metadata.get("workplace type")
        return SourceJob(external_id, str(url), JobContent(
            company=board.company,
            title=row["title"],
            description=plain_description(row["content"]) or "Description unavailable from the source.",
            location=location,
            workplace=workplace_type(workplace if isinstance(workplace, str) else location),
            employment_type=commitment if isinstance(commitment, str) and commitment.strip() else None,
            posted_on=_date(row.get("first_published") or row.get("published_at")),
            expires_on=_date(row.get("expires_at")),
            application_url=url,
            application_method="portal",
        ))


class LeverSource:
    page_size = 100
    max_pages = 100

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    @staticmethod
    def _url(board: JobBoard) -> str:
        domain = "api.eu.lever.co" if board.provider == "lever_eu" else "api.lever.co"
        return f"https://{domain}/v0/postings/{board.token}"

    def list_jobs(self, board: JobBoard) -> list[SourceJob]:
        jobs: dict[str, SourceJob] = {}
        try:
            for page in range(self.max_pages):
                rows = _fetch(self.client, self._url(board),
                              {"mode": "json", "limit": self.page_size, "skip": page * self.page_size})
                if not isinstance(rows, list) or len(rows) > self.page_size:
                    raise ValueError("Invalid Lever page.")
                for row in rows:
                    job = self._normalize(board, row)
                    if job.external_id in jobs:
                        raise ValueError("Repeated Lever posting ID.")
                    jobs[job.external_id] = job
                if len(rows) < self.page_size:
                    return list(jobs.values())
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise JobSourceError("The Lever board returned invalid postings.") from exc
        raise JobSourceError("The Lever board exceeded the discovery pagination limit.")

    def get_job(self, board: JobBoard, external_id: str) -> SourceJob | None:
        if not LEVER_ID.fullmatch(external_id):
            raise JobSourceError("Invalid Lever posting ID.")
        payload = _fetch(self.client, f"{self._url(board)}/{external_id}", {"mode": "json"}, detail=True)
        if payload is None:
            return None
        try:
            job = self._normalize(board, payload)
            if job.external_id != external_id.lower():
                raise ValueError("Unexpected Lever posting ID.")
            return job
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise JobSourceError("Lever returned an invalid posting.") from exc

    @staticmethod
    def _normalize(board: JobBoard, row: dict) -> SourceJob:
        external_id = row["id"].lower()
        if not LEVER_ID.fullmatch(external_id):
            raise ValueError("Invalid Lever posting ID.")
        categories = row.get("categories") or {}
        base = (row.get("descriptionPlain") or plain_description(row.get("description") or "")
                or row.get("openingPlain") or "")
        sections = [
            f'{item["text"].rstrip(":")}:\n{plain_description(item["content"])}'
            for item in row.get("lists") or []
        ]
        closing = row.get("additionalPlain") or plain_description(row.get("additional") or "")
        description = "\n\n".join(filter(None, [base, *sections, closing]))
        locations = categories.get("allLocations") or [categories.get("location")]
        if not isinstance(locations, list):
            raise ValueError("Invalid Lever locations.")
        location = "; ".join(dict.fromkeys(filter(None, locations))) or None
        hosted_url = _http_url(row["hostedUrl"])
        if hosted_url is None:
            raise ValueError("Lever posting is missing its URL.")
        return SourceJob(external_id, str(hosted_url), JobContent(
            company=board.company,
            title=row["text"],
            description=description or "Description unavailable from the source.",
            location=location,
            workplace=workplace_type(row.get("workplaceType")) or workplace_type(location),
            employment_type=categories.get("commitment") or None,
            posted_on=_date(row.get("createdAt")),
            expires_on=_date(row.get("expiresAt")),
            application_url=_http_url(row.get("applyUrl")) or hosted_url,
            application_method="portal",
        ))


def adapter_for(board: JobBoard, client: httpx.Client) -> JobSource:
    if board.provider == "greenhouse":
        return GreenhouseSource(client)
    return LeverSource(client)
