"""Manual add (spec F2): the candidate pastes a job's text or link.

- A link to a Greenhouse, Lever or Ashby job is read through that board's public API.
- Any other link is never fetched (no scraping): the candidate pastes the text, and the
  link is kept so they can open it.
- Pasted text is turned into a listing by the LLM.
"""

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.jobs.adapters import ADAPTERS, PoliteClient, RawJob, SourceError
from app.jobs.ingest import job_text, upsert_raw_job
from app.jobs.normalise import dedupe_key, detect_language
from app.llm import LLMClient, LLMOutputError
from app.llm.providers import LLMNotConfiguredError, LLMRefusalError, LLMUnavailableError
from app.models import Job, JobImport, JobLink, User
from app.services.matching import run_matching

log = logging.getLogger(__name__)

PROMPT_ID = "job.parse"
PROMPT_VERSION = 1
MAX_TEXT = 30000

SYSTEM_PROMPT = """You turn the text of a job advert, pasted by a job seeker, into a \
structured listing. Copy facts from the text only; never invent a company, salary or \
requirement. If something is not stated, leave it null.

- title: the job title as written.
- company: the employer's name; null if not stated.
- location: city and/or region as written.
- work_mode: "remote", "hybrid" or "onsite", only if stated.
- contract_type: "permanent", "temporary", "freelance", "internship" or "part_time", only \
if stated.
- language: the language the advert is written in, as "en", "es" or "ca".
- description: the advert's full text, cleaned of navigation, cookie notices and \
unrelated page text, keeping requirements and duties in order.
- salary_min, salary_max: yearly gross amounts as numbers, only if stated; \
salary_currency as a 3-letter code."""


class ParsedJob(BaseModel):
    title: str
    company: str | None = None
    location: str | None = None
    work_mode: Literal["remote", "hybrid", "onsite"] | None = None
    contract_type: (
        Literal["permanent", "temporary", "freelance", "internship", "part_time"] | None
    ) = None
    language: str | None = None
    description: str = ""
    salary_min: int | None = Field(None, ge=0)
    salary_max: int | None = Field(None, ge=0)
    salary_currency: str | None = Field(None, max_length=3)


_ATS_PATTERNS = [
    # Greenhouse: boards.greenhouse.io/<token>/jobs/<id> or job-boards.greenhouse.io/...
    (
        "greenhouse",
        re.compile(r"^https?://(?:job-)?boards(?:\.eu)?\.greenhouse\.io/([\w-]+)/jobs/(\d+)"),
    ),
    ("lever", re.compile(r"^https?://jobs\.(?:eu\.)?lever\.co/([\w.-]+)/([0-9a-f-]{36})")),
    ("ashby", re.compile(r"^https?://jobs\.ashbyhq\.com/([\w.%-]+)/([0-9a-f-]{36})")),
]
_CONFIG_KEY = {"greenhouse": "board_token", "lever": "site", "ashby": "board"}


def parse_ats_url(url: str) -> tuple[str, str, str] | None:
    """(kind, board, job id) for a link to a supported job board, else None."""
    for kind, pattern in _ATS_PATTERNS:
        m = pattern.match(url.strip())
        if m:
            return kind, m.group(1), m.group(2)
    return None


def _from_ats(db: Session, kind: str, board: str, external_id: str, http: PoliteClient | None):
    adapter = ADAPTERS[kind]
    raws = adapter.fetch(
        {_CONFIG_KEY[kind]: board}, http or PoliteClient(adapter.request_delay_seconds)
    )
    raw = next((r for r in raws if r.external_id == external_id), None)
    if raw is None:
        return None
    job, _ = upsert_raw_job(db, f"{kind}:{board}", raw, datetime.now(UTC))
    return job


def _from_text(
    db: Session, llm: LLMClient, user: User, text: str, url: str | None, import_id
) -> Job:
    response = llm.complete(
        db,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        model=get_settings().llm_model_job_parsing,
        system=SYSTEM_PROMPT,
        user_message=f"<job_advert>\n{text[:MAX_TEXT]}\n</job_advert>",
        user_id=user.id,
        schema=ParsedJob,
        max_tokens=8000,
    )
    p = response.parsed
    raw = RawJob(
        external_id=str(import_id),
        title=p.title.strip()[:300] or "Untitled job",
        company=(p.company or "").strip()[:200] or "Unknown company",
        description=(p.description or text)[:50000],
        url=url,
        apply_url=url,
        location=p.location,
        work_mode=p.work_mode,
        contract_type=p.contract_type,
        language=p.language if p.language in ("en", "es", "ca") else detect_language(text),
        salary_min=p.salary_min,
        salary_max=p.salary_max,
        salary_currency=(p.salary_currency or None) and p.salary_currency.upper(),
    )
    # Private to this candidate: a pasted job is not shared or merged with others.
    from app.jobs.ingest import _apply

    job = Job(title="", company="", description="", dedupe_key="", owner_user_id=user.id)
    _apply(job, raw)
    job.dedupe_key = dedupe_key(raw.company, raw.title, raw.location)
    job.last_seen_at = datetime.now(UTC)
    db.add(job)
    db.flush()
    db.add(
        JobLink(
            job_id=job.id, source_id="manual", external_id=str(import_id), url=url, apply_url=url
        )
    )
    return job


def run_import(
    db: Session,
    llm: LLMClient,
    import_id: uuid.UUID,
    text: str | None,
    url: str | None,
    *,
    http: PoliteClient | None = None,
) -> None:
    record = db.get(JobImport, import_id)
    if record is None:
        return
    user = db.get(User, record.user_id)
    error = None
    job = None
    try:
        ats = parse_ats_url(url) if url else None
        if ats:
            job = _from_ats(db, *ats, http)
            if job is None and not text:
                error = "job_not_found"
        if job is None and error is None:
            if not text or not text.strip():
                error = "paste_text"
            else:
                job = _from_text(db, llm, user, text, url, import_id)
    except SourceError:
        db.rollback()
        error = "source_unavailable"
    except (LLMOutputError, LLMRefusalError):
        db.rollback()
        error = "could_not_read"
    except LLMNotConfiguredError:
        db.rollback()
        error = "llm_not_configured"
    except LLMUnavailableError:
        db.rollback()
        error = "llm_unavailable"

    record = db.get(JobImport, import_id)
    if job is not None:
        record.status, record.job_id = "done", job.id
        audit.record(db, "jobs.manual_add", user_id=user.id, details={"job_id": str(job.id)})
        db.commit()
        # Score it straight away: the candidate chose this job.
        try:
            run_matching(db, llm, user, only_job_id=job.id)
        except Exception:  # scoring can be retried from the jobs screen
            log.exception("Scoring after manual add failed")
            db.rollback()
    else:
        record.status, record.error = "failed", error or "could_not_read"
        db.commit()


__all__ = ["job_text", "parse_ats_url", "run_import"]
