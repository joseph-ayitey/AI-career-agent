"""Read sources, normalise, deduplicate and store jobs (spec F2). Runs in the worker."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.embeddings import get_embedder
from app.jobs.adapters import ADAPTERS, PoliteClient, RawJob, SourceError
from app.jobs.normalise import dedupe_key, detect_language
from app.models import Job, JobLink, JobSource

log = logging.getLogger(__name__)

# Seed sources: public boards of companies hiring in Spain, checked on 07/12/2026.
# Curate this list with the team; switch any off with `scripts/job_sources.py disable`.
DEFAULT_SOURCES = [
    ("greenhouse:typeform", "greenhouse", "Typeform", {"board_token": "typeform"}),
    ("greenhouse:wallapop", "greenhouse", "Wallapop", {"board_token": "wallapop"}),
    ("greenhouse:cabify", "greenhouse", "Cabify", {"board_token": "cabify"}),
    (
        "adzuna:es-barcelona",
        "adzuna",
        "Adzuna, Barcelona",
        {"country": "es", "where": "Barcelona", "pages": 2},
    ),
]
DEMO_SOURCE = ("demo:jobs", "demo", "Demo jobs", {})


def ensure_default_sources(db: Session) -> None:
    """Create the seed sources once. Adzuna starts off until its keys are set."""
    s = get_settings()
    seeds = list(DEFAULT_SOURCES)
    if s.llm_provider in ("demo", "fake"):
        seeds.append(DEMO_SOURCE)
    for source_id, kind, name, config in seeds:
        if db.get(JobSource, source_id) is None:
            enabled = kind != "adzuna" or bool(s.adzuna_app_id and s.adzuna_app_key)
            db.add(JobSource(id=source_id, kind=kind, name=name, config=config, enabled=enabled))
    db.commit()


def visible_jobs_filter(now: datetime | None = None):
    """Open, recent jobs. Stale ones (closed, or older than the set age) are hidden."""
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=get_settings().job_max_age_days)
    return (
        Job.closed_at.is_(None),
        func.coalesce(Job.posted_at, Job.created_at) >= cutoff,
    )


def job_text(job: Job) -> str:
    return f"{job.title}\n{job.company}\n{job.location or ''}\n{job.description[:6000]}"


def _apply(job: Job, raw: RawJob) -> None:
    job.title = raw.title[:300]
    job.company = raw.company[:200]
    job.location = (raw.location or None) and raw.location[:300]
    job.country = raw.country
    job.work_mode = raw.work_mode
    job.contract_type = raw.contract_type
    job.language = raw.language or detect_language(raw.description)
    job.description = raw.description[:50000]
    job.salary_min, job.salary_max = raw.salary_min, raw.salary_max
    job.salary_currency = raw.salary_currency
    job.posted_at = raw.posted_at or job.posted_at
    job.dedupe_key = dedupe_key(raw.company, raw.title, raw.location)
    job.embedding = get_embedder().embed([job_text(job)])[0]


def upsert_raw_job(db: Session, source_id: str, raw: RawJob, now: datetime) -> tuple[Job, str]:
    """Store one listing. Returns the job and what happened: new | updated | merged."""
    link = db.scalar(
        select(JobLink).where(
            JobLink.source_id == source_id, JobLink.external_id == raw.external_id
        )
    )
    if link is not None:
        job = link.job
        _apply(job, raw)
        job.last_seen_at = now
        job.closed_at = None
        link.url, link.apply_url, link.last_seen_at = raw.url, raw.apply_url, now
        return job, "updated"

    key = dedupe_key(raw.company, raw.title, raw.location)
    job = db.scalar(
        select(Job).where(
            Job.dedupe_key == key, Job.owner_user_id.is_(None), Job.closed_at.is_(None)
        )
    )
    outcome = "merged"
    if job is None:
        job = Job(title="", company="", dedupe_key=key, description="")
        _apply(job, raw)
        db.add(job)
        db.flush()
        outcome = "new"
    elif len(raw.description) > len(job.description):
        _apply(job, raw)  # keep the fullest description of the duplicates
    job.last_seen_at = now
    db.add(
        JobLink(
            job_id=job.id,
            source_id=source_id,
            external_id=raw.external_id,
            url=raw.url,
            apply_url=raw.apply_url,
            last_seen_at=now,
        )
    )
    return job, outcome


def run_source(
    db: Session,
    source: JobSource,
    *,
    http: PoliteClient | None = None,
    now: datetime | None = None,
    force: bool = False,
) -> dict:
    now = now or datetime.now(UTC)
    adapter = ADAPTERS.get(source.kind)
    if adapter is None:
        return {"source": source.id, "skipped": "unknown adapter"}
    if not source.enabled:
        return {"source": source.id, "skipped": "disabled"}
    if not force and source.last_run_at and source.last_run_at + adapter.min_interval > now:
        return {"source": source.id, "skipped": "too soon (respecting the source's limits)"}

    source.last_run_at = now
    try:
        raws = adapter.fetch(
            source.config or {}, http or PoliteClient(adapter.request_delay_seconds)
        )
    except SourceError as exc:
        source.last_error = str(exc)[:300]
        audit.record(
            db, "jobs.source_failed", details={"source": source.id, "error": str(exc)[:200]}
        )
        db.commit()
        log.warning("Source %s failed: %s", source.id, exc)
        return {"source": source.id, "error": str(exc)}

    counts = {"new": 0, "updated": 0, "merged": 0}
    seen: set[str] = set()
    for raw in raws:
        if not raw.title or not raw.external_id:
            continue
        _, outcome = upsert_raw_job(db, source.id, raw, now)
        counts[outcome] += 1
        seen.add(raw.external_id)

    # Listings this source no longer shows are closed, unless another source still has them.
    gone = db.scalars(
        select(JobLink).where(
            JobLink.source_id == source.id, JobLink.external_id.not_in(seen or {""})
        )
    ).all()
    closed = 0
    for link in gone:
        others_alive = db.scalar(
            select(func.count())
            .select_from(JobLink)
            .where(
                JobLink.job_id == link.job_id,
                JobLink.id != link.id,
                JobLink.last_seen_at >= now - timedelta(days=2),
            )
        )
        job = link.job
        if not others_alive and job.closed_at is None:
            job.closed_at = now
            closed += 1

    source.last_error = None
    source.last_count = len(seen)
    audit.record(db, "jobs.source_run", details={"source": source.id, **counts, "closed": closed})
    db.commit()
    return {"source": source.id, **counts, "closed": closed}


def run_all_sources(db: Session, *, force: bool = False) -> list[dict]:
    ensure_default_sources(db)
    results = []
    for source in db.scalars(select(JobSource).order_by(JobSource.id)).all():
        results.append(run_source(db, source, force=force))
    return results


def visible_to(user_id):
    return or_(Job.owner_user_id.is_(None), Job.owner_user_id == user_id)
