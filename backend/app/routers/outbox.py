"""Approve-and-send endpoints. See services/outbox.py for the rules."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import (
    Application,
    Document,
    Email,
    Job,
    OutgoingEmail,
    OutgoingKind,
    OutgoingStatus,
    User,
)
from app.services.outbox import (
    OutboxError,
    approve,
    create_application_email,
    create_reply,
)
from app.services.tracker import find_duplicate
from app.tasks import Queue, get_queue

router = APIRouter(tags=["outbox"])


class Attachment(BaseModel):
    id: uuid.UUID
    kind: str
    version: int


class OutgoingOut(BaseModel):
    id: uuid.UUID
    kind: str
    application_id: uuid.UUID | None
    reply_to_email_id: uuid.UUID | None
    to_address: str
    subject: str
    body: str
    attachments: list[Attachment]
    status: str
    error: str | None
    approved_at: datetime | None
    sent_at: datetime | None


class OutgoingIn(BaseModel):
    to_address: str | None = Field(None, max_length=320)
    subject: str | None = Field(None, min_length=1, max_length=500)
    body: str | None = Field(None, max_length=10_000)


class SendIn(BaseModel):
    # The screen sends true only after the candidate ticks "I have read this email".
    confirm: Literal[True]
    force: bool = False  # sent anyway after a duplicate-application warning


def outgoing_out(db: Session, row: OutgoingEmail) -> OutgoingOut:
    attachments = []
    for doc_id in row.document_ids or []:
        doc = db.get(Document, uuid.UUID(doc_id))
        if doc is not None:
            attachments.append(Attachment(id=doc.id, kind=doc.kind, version=doc.version))
    return OutgoingOut(
        id=row.id,
        kind=row.kind,
        application_id=row.application_id,
        reply_to_email_id=row.reply_to_email_id,
        to_address=row.to_address,
        subject=row.subject,
        body=row.body,
        attachments=attachments,
        status=row.status,
        error=row.error,
        approved_at=row.approved_at,
        sent_at=row.sent_at,
    )


def _conflict(code: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, {"code": code, "message": code})


def _own(db: Session, user: User, outgoing_id: uuid.UUID) -> OutgoingEmail:
    row = db.get(OutgoingEmail, outgoing_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return row


@router.get("/outbox", response_model=list[OutgoingOut])
def list_outbox(
    application_id: uuid.UUID | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = select(OutgoingEmail).where(OutgoingEmail.user_id == user.id)
    if application_id:
        q = q.where(OutgoingEmail.application_id == application_id)
    rows = db.scalars(q.order_by(OutgoingEmail.created_at.desc())).all()
    return [outgoing_out(db, r) for r in rows]


@router.post("/emails/{email_id}/reply", response_model=OutgoingOut)
def start_reply(
    email_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    email = db.get(Email, email_id)
    if email is None or email.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Email not found")
    try:
        return outgoing_out(db, create_reply(db, user, email))
    except OutboxError as exc:
        raise _conflict(exc.code) from exc


@router.post("/applications/{app_id}/email", response_model=OutgoingOut)
def start_application_email(
    app_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    app_row = db.get(Application, app_id)
    if app_row is None or app_row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Application not found")
    try:
        return outgoing_out(db, create_application_email(db, user, app_row))
    except OutboxError as exc:
        raise _conflict(exc.code) from exc


@router.patch("/outbox/{outgoing_id}", response_model=OutgoingOut)
def edit_outgoing(
    outgoing_id: uuid.UUID,
    body: OutgoingIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _own(db, user, outgoing_id)
    if row.status not in (OutgoingStatus.DRAFT.value, OutgoingStatus.FAILED.value):
        raise _conflict("already_sent")
    if body.to_address is not None:
        row.to_address = body.to_address.strip()
    if body.subject is not None:
        row.subject = body.subject.strip()
    if body.body is not None:
        row.body = body.body
    if row.status == OutgoingStatus.FAILED.value:
        row.status, row.error = OutgoingStatus.DRAFT.value, None
    db.commit()
    return outgoing_out(db, row)


@router.post("/outbox/{outgoing_id}/send", status_code=status.HTTP_202_ACCEPTED)
def send_outgoing(
    outgoing_id: uuid.UUID,
    body: SendIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: Queue = Depends(get_queue),
):
    row = _own(db, user, outgoing_id)
    if row.kind == OutgoingKind.APPLICATION.value and row.application_id and not body.force:
        app_row = db.get(Application, row.application_id)
        other = find_duplicate(db, app_row) if app_row else None
        if other is not None:
            job = db.get(Job, other.job_id)
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {
                    "code": "duplicate",
                    "message": "You already applied to this job.",
                    "application_id": str(other.id),
                    "title": job.title,
                    "company": job.company,
                },
            )
    try:
        approve(db, user, row)
    except OutboxError as exc:
        raise _conflict(exc.code) from exc
    queue.enqueue("outbox.send", str(row.id))
    return {"queued": True}


@router.delete("/outbox/{outgoing_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_outgoing(
    outgoing_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    row = _own(db, user, outgoing_id)
    if row.status == OutgoingStatus.QUEUED.value:
        raise _conflict("already_sent")
    if row.status == OutgoingStatus.SENT.value:
        # Sent emails stay in the history of the application; only drafts are deleted.
        raise _conflict("already_sent")
    db.delete(row)
    db.commit()
