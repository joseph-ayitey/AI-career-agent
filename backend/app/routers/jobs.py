"""Jobs and matches (F2, F3). Everything that calls outside services is queued."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.deps import get_current_user
from app.jobs.ingest import ensure_default_sources, visible_jobs_filter, visible_to
from app.models import Application, AuditLog, Job, JobImport, JobLink, JobSource, Match, User
from app.tasks import Queue, get_queue

router = APIRouter(prefix="/jobs", tags=["jobs"])

REFRESH_COOLDOWN = timedelta(seconds=60)


class LinkOut(BaseModel):
    source_id: str
    url: str | None
    apply_url: str | None


class JobOut(BaseModel):
    id: uuid.UUID
    title: str
    company: str
    location: str | None
    work_mode: str | None
    contract_type: str | None
    language: str | None
    posted_at: datetime | None
    closed: bool
    manual: bool
    links: list[LinkOut]


class JobDetailOut(JobOut):
    description: str
    apply_emails: list[str] = []


class MatchOut(BaseModel):
    id: uuid.UUID
    job: JobOut
    score: int | None
    similarity: float
    summary: str | None
    requirements: list[dict]
    deal_breakers: list[str]
    essential_missing: bool
    feedback: str | None
    feedback_note: str | None
    dismissed: bool
    outdated: bool
    application_id: uuid.UUID | None
    application_status: str | None


class MatchesOut(BaseModel):
    matches: list[MatchOut]
    last_run: dict | None
    unassessed: int


class FeedbackIn(BaseModel):
    feedback: Literal["good", "wrong"] | None
    note: str | None = Field(None, max_length=500)


class ImportIn(BaseModel):
    text: str | None = Field(None, max_length=30000)
    url: str | None = Field(None, max_length=1000)

    @field_validator("url")
    @classmethod
    def _http_only(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip()
        if not v.startswith(("http://", "https://")):
            raise ValueError("The link must start with http:// or https://")
        return v


class ImportOut(BaseModel):
    id: uuid.UUID
    status: str
    error: str | None
    job_id: uuid.UUID | None


class SourceOut(BaseModel):
    id: str
    kind: str
    name: str
    enabled: bool
    last_run_at: datetime | None
    last_error: str | None
    last_count: int | None


def job_out(job: Job, user_id: uuid.UUID, detail: bool = False) -> JobOut:
    data = dict(
        id=job.id,
        title=job.title,
        company=job.company,
        location=job.location,
        work_mode=job.work_mode,
        contract_type=job.contract_type,
        language=job.language,
        posted_at=job.posted_at,
        closed=job.closed_at is not None,
        manual=job.owner_user_id == user_id,
        links=[
            LinkOut(source_id=lk.source_id, url=lk.url, apply_url=lk.apply_url) for lk in job.links
        ],
    )
    if detail:
        from app.jobs.normalise import apply_emails

        return JobDetailOut(
            **data, description=job.description, apply_emails=apply_emails(job.description)
        )
    return JobOut(**data)


def _current_version(db: Session, user: User) -> str | None:
    from app.services.profile_data import load_profile, profile_version

    facts, prefs = load_profile(db, user)
    return profile_version(facts, prefs) if facts else None


@router.get("/matches", response_model=MatchesOut)
def list_matches(
    show_dismissed: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = (
        select(Match, Job)
        .join(Job, Job.id == Match.job_id)
        .where(Match.user_id == user.id, *visible_jobs_filter())
    )
    if not show_dismissed:
        query = query.where(Match.dismissed.is_(False))
    rows = db.execute(query).all()
    apps = {
        a.job_id: a for a in db.scalars(select(Application).where(Application.user_id == user.id))
    }
    version = _current_version(db, user)
    out, unassessed = [], 0
    for m, job in rows:
        if m.score is None:
            unassessed += 1
            continue
        app_row = apps.get(job.id)
        out.append(
            MatchOut(
                id=m.id,
                job=job_out(job, user.id),
                score=m.score,
                similarity=m.similarity,
                summary=m.summary,
                requirements=m.requirements,
                deal_breakers=m.deal_breakers,
                essential_missing=m.essential_missing,
                feedback=m.feedback,
                feedback_note=m.feedback_note,
                dismissed=m.dismissed,
                outdated=version is not None and m.profile_version != version,
                application_id=app_row.id if app_row else None,
                application_status=app_row.status if app_row else None,
            )
        )
    out.sort(key=lambda m: (-(m.score or 0), -m.similarity))
    last = db.scalar(
        select(AuditLog)
        .where(AuditLog.user_id == user.id, AuditLog.action == "match.run")
        .order_by(desc(AuditLog.id))
        .limit(1)
    )
    last_run = {**last.details, "at": last.created_at.isoformat()} if last else None
    return MatchesOut(matches=out, last_run=last_run, unassessed=unassessed)


@router.post("/matches/refresh", status_code=status.HTTP_202_ACCEPTED)
def refresh_matches(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    recent = db.scalar(
        select(AuditLog.id).where(
            AuditLog.user_id == user.id,
            AuditLog.action == "match.requested",
            AuditLog.created_at > datetime.now(UTC) - REFRESH_COOLDOWN,
        )
    )
    if recent:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Matches are already being refreshed."
        )
    audit.record(db, "match.requested", user_id=user.id)
    db.commit()
    queue.enqueue("matches.refresh", str(user.id))
    return {"queued": True}


def _own_match(db: Session, user: User, match_id: uuid.UUID) -> Match:
    m = db.get(Match, match_id)
    if m is None or m.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Match not found")
    return m


@router.post("/matches/{match_id}/feedback")
def match_feedback(
    match_id: uuid.UUID,
    body: FeedbackIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The candidate marks a match right or wrong; stored for tuning (spec F3)."""
    m = _own_match(db, user, match_id)
    m.feedback = body.feedback
    m.feedback_note = (body.note or "").strip() or None
    audit.record(
        db,
        "match.feedback",
        user_id=user.id,
        details={"match_id": str(m.id), "feedback": body.feedback},
    )
    db.commit()
    return {"feedback": m.feedback, "feedback_note": m.feedback_note}


@router.post("/matches/{match_id}/dismiss")
def dismiss_match(
    match_id: uuid.UUID,
    dismissed: bool = True,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    m = _own_match(db, user, match_id)
    m.dismissed = dismissed
    db.commit()
    return {"dismissed": m.dismissed}


@router.post("/import", response_model=ImportOut, status_code=status.HTTP_202_ACCEPTED)
def import_job(
    body: ImportIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    text = (body.text or "").strip() or None
    if not text and not body.url:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Paste the job's text or link.")
    record = JobImport(user_id=user.id)
    db.add(record)
    db.commit()
    queue.enqueue("jobs.import", str(record.id), text or "", body.url or "")
    db.refresh(record)
    return ImportOut(id=record.id, status=record.status, error=record.error, job_id=record.job_id)


@router.get("/import/{import_id}", response_model=ImportOut)
def get_import(
    import_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    record = db.get(JobImport, import_id)
    if record is None or record.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return ImportOut(id=record.id, status=record.status, error=record.error, job_id=record.job_id)


@router.get("/sources", response_model=list[SourceOut])
def list_sources(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Where jobs come from, for transparency. Sources are managed with scripts/job_sources.py."""
    ensure_default_sources(db)
    return [
        SourceOut(
            id=s.id,
            kind=s.kind,
            name=s.name,
            enabled=s.enabled,
            last_run_at=s.last_run_at,
            last_error=s.last_error,
            last_count=s.last_count,
        )
        for s in db.scalars(select(JobSource).order_by(JobSource.id))
    ]


@router.get("/{job_id}", response_model=JobDetailOut)
def get_job(
    job_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    job = db.scalar(select(Job).where(Job.id == job_id, visible_to(user.id)))
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job_out(job, user.id, detail=True)


__all__ = ["JobLink", "job_out", "router"]
