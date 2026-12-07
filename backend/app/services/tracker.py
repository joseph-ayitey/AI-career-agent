"""Application tracker (spec F6): statuses, history, duplicate warnings, pilot metrics."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.models import Application, ApplicationEvent, ApplicationStatus, Job

# Statuses that mean the candidate has sent the application.
SUBMITTED = {
    ApplicationStatus.APPLIED,
    ApplicationStatus.RESPONSE,
    ApplicationStatus.INTERVIEW,
    ApplicationStatus.OFFER,
    ApplicationStatus.REJECTED,
}
# Order used to decide whether an email suggestion moves an application forward.
PROGRESS = [
    ApplicationStatus.SAVED,
    ApplicationStatus.PREPARING,
    ApplicationStatus.APPLIED,
    ApplicationStatus.RESPONSE,
    ApplicationStatus.INTERVIEW,
    ApplicationStatus.OFFER,
]


class DuplicateApplication(Exception):
    def __init__(self, other: Application, job: Job) -> None:
        self.other, self.job = other, job


def find_duplicate(db: Session, app_row: Application) -> Application | None:
    """Another application already sent for the same job (same listing, or the same
    company + similar title + location under another link)."""
    job = db.get(Job, app_row.job_id)
    rows = db.execute(
        select(Application, Job)
        .join(Job, Job.id == Application.job_id)
        .where(
            Application.user_id == app_row.user_id,
            Application.id != app_row.id,
            Application.status.in_([s.value for s in SUBMITTED]),
        )
    ).all()
    for other, other_job in rows:
        if other_job.dedupe_key == job.dedupe_key:
            return other
    return None


def get_or_create(db: Session, user_id, job_id) -> tuple[Application, bool]:
    row = db.scalar(
        select(Application).where(Application.user_id == user_id, Application.job_id == job_id)
    )
    if row is not None:
        return row, False
    row = Application(user_id=user_id, job_id=job_id, status=ApplicationStatus.SAVED.value)
    db.add(row)
    db.flush()
    db.add(ApplicationEvent(application_id=row.id, from_status=None, to_status=row.status))
    audit.record(
        db, "application.created", user_id=user_id, details={"application_id": str(row.id)}
    )
    return row, True


def change_status(
    db: Session,
    app_row: Application,
    to_status: ApplicationStatus,
    *,
    source: str = "user",
    force: bool = False,
) -> Application:
    """Move an application, logging the change with its date. Applying twice to the same
    job raises DuplicateApplication unless the candidate confirmed (force)."""
    if to_status.value == app_row.status:
        return app_row
    # Moving straight to e.g. "interview" also means the candidate applied.
    first_submission = to_status in SUBMITTED and app_row.applied_at is None
    if first_submission and not force:
        other = find_duplicate(db, app_row)
        if other is not None:
            raise DuplicateApplication(other, db.get(Job, other.job_id))
    db.add(
        ApplicationEvent(
            application_id=app_row.id,
            from_status=app_row.status,
            to_status=to_status.value,
            source=source,
        )
    )
    if first_submission:
        app_row.applied_at = datetime.now(UTC)
    app_row.status = to_status.value
    audit.record(
        db,
        "application.status",
        user_id=app_row.user_id,
        details={"application_id": str(app_row.id), "to": to_status.value, "source": source},
    )
    return app_row


def is_forward(current: str, suggested: str) -> bool:
    """Whether an email-suggested status is news (not a step back)."""
    if suggested == current:
        return False
    if suggested in (ApplicationStatus.REJECTED, ApplicationStatus.OFFER):
        return current not in (
            ApplicationStatus.REJECTED,
            ApplicationStatus.WITHDRAWN,
            ApplicationStatus.OFFER,
        )
    order = [s.value for s in PROGRESS]
    if current not in order or suggested not in order:
        return False
    return order.index(suggested) > order.index(current)


def pilot_metrics(db: Session, user_id) -> dict:
    """Spec section 7, from the status history: applications, responses, interviews."""
    apps = db.scalars(select(Application).where(Application.user_id == user_id)).all()
    ids = [a.id for a in apps]
    events = (
        db.scalars(select(ApplicationEvent).where(ApplicationEvent.application_id.in_(ids))).all()
        if ids
        else []
    )
    reached: dict = {}
    for e in events:
        reached.setdefault(e.application_id, set()).add(e.to_status)
    applied = [a for a in apps if a.applied_at is not None]
    responded = [
        a
        for a in applied
        if reached.get(a.id, set()) & {"response", "interview", "offer", "rejected"}
    ]
    interviews = [a for a in applied if reached.get(a.id, set()) & {"interview", "offer"}]
    by_status: dict[str, int] = {}
    for a in apps:
        by_status[a.status] = by_status.get(a.status, 0) + 1
    return {
        "by_status": by_status,
        "applications_sent": len(applied),
        "responses": len(responded),
        "interviews": len(interviews),
        "response_rate": round(len(responded) / len(applied), 3) if applied else None,
        "interview_rate": round(len(interviews) / len(applied), 3) if applied else None,
    }
