"""One interface for every job source (spec F2).

Adding a source means one new module in this package and one line in `ADAPTERS`
(adapters/__init__.py). Nothing else changes. Each adapter records the source's terms
and rate limits, and the runner (jobs/ingest.py) respects them.
"""

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

import httpx

# A generic client name: no personal or organisation contact details go to job sources.
USER_AGENT = "career-agent-job-discovery/0.1"


@dataclass
class RawJob:
    external_id: str
    title: str
    company: str
    description: str  # plain text
    url: str | None = None
    apply_url: str | None = None
    location: str | None = None
    country: str | None = None
    work_mode: str | None = None
    contract_type: str | None = None
    language: str | None = None
    posted_at: datetime | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    extra: dict = field(default_factory=dict)


class SourceError(Exception):
    """The source could not be read this time (network, bad response, missing keys)."""


class Adapter(Protocol):
    kind: str
    # Plain-language summary of the source's terms, and where they are published.
    terms: str
    # Do not run the same source more often than this.
    min_interval: timedelta
    # Pause between two requests to the same source.
    request_delay_seconds: float

    def fetch(self, config: dict, http: "PoliteClient") -> list[RawJob]: ...


class PoliteClient:
    """HTTP client that waits between requests and never retries aggressively."""

    def __init__(self, delay_seconds: float = 1.0, client: httpx.Client | None = None) -> None:
        self.delay_seconds = delay_seconds
        self.client = client or httpx.Client(
            timeout=20.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        )
        self._last = 0.0

    def get_json(self, url: str, params: dict | None = None):
        wait = self._last + self.delay_seconds - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            resp = self.client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise SourceError(f"network error: {type(exc).__name__}") from exc
        finally:
            self._last = time.monotonic()
        if resp.status_code == 429:
            raise SourceError("rate limited by source (429); will try at the next run")
        if resp.status_code >= 400:
            raise SourceError(f"source answered HTTP {resp.status_code}")
        try:
            return resp.json()
        except ValueError as exc:
            raise SourceError("source returned invalid JSON") from exc
