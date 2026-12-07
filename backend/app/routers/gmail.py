"""Gmail connection and the sorted inbox (F7). The app never sends email."""

import base64
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.models import Application, ApplicationStatus, ConsentType, Email, GmailAccount, Job, User
from app.services.account import has_consent
from app.services.gmail import auth_url, disconnect, google_configured, read_state
from app.services.outbox import can_send
from app.services.tracker import change_status, is_forward
from app.tasks import Queue, get_queue

router = APIRouter(tags=["gmail"])

SYNC_COOLDOWN = timedelta(seconds=60)


class GmailStatusOut(BaseModel):
    connected: bool
    demo: bool
    google_email: str | None
    last_sync_at: datetime | None
    last_error: str | None
    google_available: bool
    demo_available: bool
    consent: bool
    can_send: bool = False  # this connection may send approved emails
    send_available: bool = False  # the server asks Google for sending permission


class EmailOut(BaseModel):
    id: uuid.UUID
    sender: str
    subject: str
    snippet: str
    received_at: datetime | None
    category: str
    model_category: str
    corrected: bool
    application_id: uuid.UUID | None
    application_label: str | None
    application_status: str | None
    suggested_status: str | None
    suggestion_state: str | None
    draft_reply: str | None


class CategoryIn(BaseModel):
    category: Literal[
        "acknowledgement",
        "rejection",
        "interview_invite",
        "information_request",
        "recruiter_outreach",
        "other",
    ]


class SuggestionIn(BaseModel):
    accept: bool


def _demo_allowed() -> bool:
    return not google_configured() or get_settings().llm_provider == "demo"


def _require_consent(db: Session, user: User) -> None:
    if not has_consent(db, user, ConsentType.GMAIL_ACCESS):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            {
                "code": "consent_required",
                "message": "Turn on Gmail access in your permissions first.",
            },
        )


@router.get("/gmail/status", response_model=GmailStatusOut)
def gmail_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    account = db.get(GmailAccount, user.id)
    return GmailStatusOut(
        connected=account is not None,
        demo=bool(account and account.demo),
        google_email=account.google_email if account else None,
        last_sync_at=account.last_sync_at if account else None,
        last_error=account.last_error if account else None,
        google_available=google_configured(),
        demo_available=_demo_allowed(),
        consent=has_consent(db, user, ConsentType.GMAIL_ACCESS),
        can_send=can_send(account),
        send_available=get_settings().gmail_allow_send,
    )


@router.post("/gmail/connect")
def gmail_connect(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    _require_consent(db, user)
    if not google_configured():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "google_not_configured", "message": "Gmail isn't set up on this server yet."},
        )
    return {"url": auth_url(user.id)}


@router.post("/gmail/connect-demo", status_code=status.HTTP_202_ACCEPTED)
def gmail_connect_demo(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    _require_consent(db, user)
    if not _demo_allowed():
        raise HTTPException(status.HTTP_409_CONFLICT, "The demo inbox is off on this server.")
    if db.get(GmailAccount, user.id) is None:
        db.add(GmailAccount(user_id=user.id, demo=True, google_email=None))
        audit.record(db, "gmail.connected", user_id=user.id, details={"demo": True})
        db.commit()
    queue.enqueue("gmail.sync", str(user.id))
    return {"queued": True}


@router.get("/gmail/callback")
def gmail_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    base = get_settings().app_base_url
    if error or not code or not state:
        return RedirectResponse(f"{base}/inbox?gmail=cancelled", status_code=303)
    if read_state(state) != user.id:
        return RedirectResponse(f"{base}/inbox?gmail=failed", status_code=303)
    _require_consent(db, user)
    # Token exchange is an outside call, so the worker does it.
    queue.enqueue("gmail.connect", str(user.id), code)
    return RedirectResponse(f"{base}/inbox?gmail=connecting", status_code=303)


@router.post("/gmail/sync", status_code=status.HTTP_202_ACCEPTED)
def gmail_sync(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    account = db.get(GmailAccount, user.id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Gmail is not connected")
    if account.last_sync_at and account.last_sync_at > datetime.now(UTC) - SYNC_COOLDOWN:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Checked less than a minute ago.")
    queue.enqueue("gmail.sync", str(user.id))
    return {"queued": True}


@router.delete("/gmail", status_code=status.HTTP_204_NO_CONTENT)
def gmail_disconnect(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    """Deletes every stored email and the connection, then revokes the token at Google."""
    token = disconnect(db, user.id)
    if token:
        queue.enqueue("gmail.revoke", base64.b64encode(token).decode())


def _email_out(e: Email, apps: dict) -> EmailOut:
    pair = apps.get(e.application_id)
    state = e.suggestion_state
    if state == "pending" and pair and not is_forward(pair[0].status, e.suggested_status or ""):
        state = "outdated"  # the application already moved on; nothing to suggest
    return EmailOut(
        id=e.id,
        sender=e.sender,
        subject=e.subject,
        snippet=e.snippet,
        received_at=e.received_at,
        category=e.user_category or e.category,
        model_category=e.category,
        corrected=e.user_category is not None and e.user_category != e.category,
        application_id=e.application_id,
        application_label=f"{pair[1].title} · {pair[1].company}" if pair else None,
        application_status=pair[0].status if pair else None,
        suggested_status=e.suggested_status,
        suggestion_state=state,
        draft_reply=e.draft_reply,
    )


def _apps(db: Session, user_id) -> dict:
    return {
        a.id: (a, j)
        for a, j in db.execute(
            select(Application, Job)
            .join(Job, Job.id == Application.job_id)
            .where(Application.user_id == user_id)
        ).all()
    }


@router.get("/emails", response_model=list[EmailOut])
def list_emails(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    apps = _apps(db, user.id)
    rows = db.scalars(
        select(Email).where(Email.user_id == user.id).order_by(Email.received_at.desc().nullslast())
    ).all()
    return [_email_out(e, apps) for e in rows]


@router.get("/emails/stats")
def email_stats(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """Pilot metric: candidate corrections ÷ emails sorted (spec section 7)."""
    rows = db.scalars(select(Email).where(Email.user_id == user.id)).all()
    corrected = sum(1 for e in rows if e.user_category and e.user_category != e.category)
    return {
        "sorted": len(rows),
        "corrected": corrected,
        "correction_rate": round(corrected / len(rows), 3) if rows else None,
    }


def _own_email(db: Session, user: User, email_id: uuid.UUID) -> Email:
    e = db.get(Email, email_id)
    if e is None or e.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Email not found")
    return e


@router.patch("/emails/{email_id}", response_model=EmailOut)
def correct_category(
    email_id: uuid.UUID,
    body: CategoryIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    e = _own_email(db, user, email_id)
    e.user_category = body.category
    audit.record(
        db,
        "email.corrected",
        user_id=user.id,
        details={"email_id": str(e.id), "from": e.category, "to": body.category},
    )
    db.commit()
    return _email_out(e, _apps(db, user.id))


@router.post("/emails/{email_id}/suggestion", response_model=EmailOut)
def answer_suggestion(
    email_id: uuid.UUID,
    body: SuggestionIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The candidate confirms or dismisses a status change suggested from an email (spec F6)."""
    e = _own_email(db, user, email_id)
    if e.suggestion_state != "pending" or not e.suggested_status or not e.application_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to confirm")
    if body.accept:
        app_row = db.get(Application, e.application_id)
        change_status(
            db, app_row, ApplicationStatus(e.suggested_status), source="email", force=True
        )
        e.suggestion_state = "accepted"
    else:
        e.suggestion_state = "dismissed"
    db.commit()
    return _email_out(e, _apps(db, user.id))
