"""Approve-and-send: replies to recruiting emails and applications by email.

Rules:
- Nothing is sent without the candidate approving the final text (an explicit confirm
  on the send request). The app never sends on its own.
- Emails go out from the candidate's own mailbox (Gmail with gmail.send), never from the
  app's address, so replies come back to them.
- Applications can only attach exported documents: those passed the claim check.
- A daily limit per user stops a mistake (or a stolen session) from sending in bulk.

Drafts are built here from templates and the stored reply draft; the worker sends.
"""

import base64
import re
import uuid
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from typing import Protocol

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.jobs.normalise import apply_emails
from app.models import (
    Application,
    ApplicationStatus,
    ContactDetails,
    Document,
    DocumentStatus,
    Email,
    GmailAccount,
    Job,
    OutgoingEmail,
    OutgoingKind,
    OutgoingStatus,
    User,
)
from app.services.gmail import API, GmailError, access_token
from app.services.tracker import SUBMITTED, change_status
from app.storage import Storage


class OutboxError(Exception):
    """Carries a short code the screen translates."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


TEXTS = {
    "en": {
        "subject": "Application: {title}",
        "body": "Dear hiring team,\n\nPlease find attached my CV and cover letter for the "
        "{title} position at {company}.\n\nThank you for your time. I look forward to hearing "
        "from you.\n\nKind regards,\n{name}",
    },
    "es": {
        "subject": "Candidatura: {title}",
        "body": "Estimado equipo de selección:\n\nAdjunto mi CV y carta de presentación para el "
        "puesto de {title} en {company}.\n\nGracias por vuestro tiempo. Quedo a la espera de "
        "vuestra respuesta.\n\nUn saludo,\n{name}",
    },
    "ca": {
        "subject": "Candidatura: {title}",
        "body": "Benvolgut equip de selecció,\n\nAdjunto el meu CV i la carta de presentació "
        "per al lloc de {title} a {company}.\n\nGràcies pel vostre temps. Resto a l'espera de "
        "la vostra resposta.\n\nSalutacions,\n{name}",
    },
}

FILE_NAMES = {
    "en": {"cv": "CV", "cover_letter": "Cover letter"},
    "es": {"cv": "CV", "cover_letter": "Carta de presentacion"},
    "ca": {"cv": "CV", "cover_letter": "Carta de presentacio"},
}


# --- Sending ------------------------------------------------------------------------


class Sender(Protocol):
    def send(self, raw: bytes, thread_id: str | None) -> str: ...


class GmailSender:
    def __init__(self, token: str, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(timeout=30.0)
        self.headers = {"Authorization": f"Bearer {token}"}

    def send(self, raw: bytes, thread_id: str | None) -> str:
        payload = {"raw": base64.urlsafe_b64encode(raw).decode()}
        if thread_id:
            payload["threadId"] = thread_id
        try:
            resp = self.client.post(f"{API}/messages/send", json=payload, headers=self.headers)
        except httpx.HTTPError as exc:
            raise GmailError(f"network error: {type(exc).__name__}") from exc
        if resp.status_code == 403:
            raise GmailError("send not allowed")
        if resp.status_code >= 400:
            raise GmailError(f"Gmail answered HTTP {resp.status_code}")
        return resp.json().get("id", "")


class DemoSender:
    """The demo inbox: nothing leaves the app. Records what would have been sent."""

    def __init__(self) -> None:
        self.sent: list[bytes] = []

    def send(self, raw: bytes, thread_id: str | None) -> str:
        self.sent.append(raw)
        return f"demo-sent-{uuid.uuid4().hex[:12]}"


def sender_for(account: GmailAccount) -> Sender:
    if account.demo:
        return DemoSender()
    return GmailSender(access_token(account))


def can_send(account: GmailAccount | None) -> bool:
    return account is not None and (account.demo or account.can_send)


# --- Drafts -------------------------------------------------------------------------


def _address(sender: str) -> str:
    return parseaddr(sender)[1].lower()


def create_reply(db: Session, user: User, email: Email) -> OutgoingEmail:
    """A draft answer to a stored email, from its reply draft. Reuses an open draft."""
    existing = db.scalar(
        select(OutgoingEmail).where(
            OutgoingEmail.user_id == user.id,
            OutgoingEmail.reply_to_email_id == email.id,
            OutgoingEmail.status.in_([OutgoingStatus.DRAFT.value, OutgoingStatus.FAILED.value]),
        )
    )
    if existing is not None:
        return existing
    to = _address(email.sender)
    if not to:
        raise OutboxError("no_address")
    subject = email.subject if re.match(r"(?i)^re:", email.subject) else f"Re: {email.subject}"
    row = OutgoingEmail(
        user_id=user.id,
        kind=OutgoingKind.REPLY.value,
        application_id=email.application_id,
        reply_to_email_id=email.id,
        to_address=to,
        subject=subject[:500],
        body=email.draft_reply or "",
        document_ids=[],
    )
    db.add(row)
    db.commit()
    return row


def latest_exported(db: Session, application_id: uuid.UUID) -> list[Document]:
    """The newest exported CV and cover letter of an application."""
    out = []
    for kind in ("cv", "cover_letter"):
        doc = db.scalar(
            select(Document)
            .where(
                Document.application_id == application_id,
                Document.kind == kind,
                Document.status == DocumentStatus.EXPORTED.value,
            )
            .order_by(Document.version.desc())
            .limit(1)
        )
        if doc is not None:
            out.append(doc)
    return out


def create_application_email(db: Session, user: User, app_row: Application) -> OutgoingEmail:
    existing = db.scalar(
        select(OutgoingEmail).where(
            OutgoingEmail.user_id == user.id,
            OutgoingEmail.application_id == app_row.id,
            OutgoingEmail.kind == OutgoingKind.APPLICATION.value,
            OutgoingEmail.status.in_([OutgoingStatus.DRAFT.value, OutgoingStatus.FAILED.value]),
        )
    )
    if existing is not None:
        return existing
    job = db.get(Job, app_row.job_id)
    addresses = apply_emails(job.description or "")
    docs = latest_exported(db, app_row.id)
    if not any(d.kind == "cv" for d in docs):
        raise OutboxError("export_first")
    lang = next((d.language for d in docs if d.kind == "cover_letter"), None) or docs[0].language
    t = TEXTS.get(lang, TEXTS["en"])
    contact = db.get(ContactDetails, user.id)
    name = (contact.full_name if contact and contact.full_name else "[your name]").strip()
    row = OutgoingEmail(
        user_id=user.id,
        kind=OutgoingKind.APPLICATION.value,
        application_id=app_row.id,
        to_address=addresses[0] if addresses else "",
        subject=t["subject"].format(title=job.title)[:500],
        body=t["body"].format(title=job.title, company=job.company, name=name),
        document_ids=[str(d.id) for d in docs],
    )
    db.add(row)
    db.commit()
    return row


# --- Approval and sending -----------------------------------------------------------


def sent_today(db: Session, user_id) -> int:
    since = datetime.now(UTC) - timedelta(days=1)
    return db.scalar(
        select(func.count())
        .select_from(OutgoingEmail)
        .where(
            OutgoingEmail.user_id == user_id,
            OutgoingEmail.approved_at.is_not(None),
            OutgoingEmail.approved_at > since,
        )
    )


def approve(db: Session, user: User, row: OutgoingEmail) -> None:
    """The candidate approved this exact text. Checks run here; the worker sends."""
    if row.status not in (OutgoingStatus.DRAFT.value, OutgoingStatus.FAILED.value):
        raise OutboxError("already_sent")
    if not can_send(db.get(GmailAccount, user.id)):
        raise OutboxError("cannot_send")
    _, address = parseaddr(row.to_address)
    if not address or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
        raise OutboxError("bad_address")
    if not row.body.strip() or re.search(r"\[[^\]]{2,60}\]", row.body):
        raise OutboxError("placeholders")  # e.g. [your available days and times]
    if sent_today(db, user.id) >= get_settings().outbox_daily_limit:
        raise OutboxError("daily_limit")
    row.status = OutgoingStatus.QUEUED.value
    row.error = None
    row.approved_at = datetime.now(UTC)
    audit.record(
        db,
        "email.approved",
        user_id=user.id,
        details={"outgoing_id": str(row.id), "kind": row.kind},
    )
    db.commit()


def build_message(
    db: Session, storage: Storage, user: User, row: OutgoingEmail, from_address: str | None
) -> tuple[bytes, str | None]:
    msg = EmailMessage()
    contact = db.get(ContactDetails, user.id)
    name = contact.full_name if contact and contact.full_name else None
    if from_address:
        msg["From"] = formataddr((name, from_address)) if name else from_address
    msg["To"] = row.to_address
    msg["Subject"] = row.subject
    thread_id = None
    if row.reply_to_email_id:
        original = db.get(Email, row.reply_to_email_id)
        if original is not None:
            thread_id = original.thread_id
            if original.rfc_message_id:
                msg["In-Reply-To"] = original.rfc_message_id
                msg["References"] = original.rfc_message_id
    msg.set_content(row.body)
    for doc_id in row.document_ids or []:
        doc = db.get(Document, uuid.UUID(doc_id))
        if doc is None or doc.user_id != user.id or not doc.pdf_key:
            raise OutboxError("attachment_missing")
        label = FILE_NAMES.get(doc.language, FILE_NAMES["en"])[doc.kind]
        msg.add_attachment(
            storage.get(doc.pdf_key),
            maintype="application",
            subtype="pdf",
            filename=f"{label} - {name or 'candidate'}.pdf",
        )
    return msg.as_bytes(), thread_id


def run_send(
    db: Session, storage: Storage, outgoing_id: uuid.UUID, sender: Sender | None = None
) -> str:
    row = db.get(OutgoingEmail, outgoing_id)
    if row is None or row.status != OutgoingStatus.QUEUED.value:
        return "skipped"
    user = db.get(User, row.user_id)
    account = db.get(GmailAccount, user.id)
    try:
        if not can_send(account):
            raise OutboxError("cannot_send")
        raw, thread_id = build_message(
            db, storage, user, row, None if account.demo else account.google_email
        )
        message_id = (sender or sender_for(account)).send(raw, thread_id)
    except OutboxError as exc:
        return _failed(db, row, exc.code)
    except GmailError as exc:
        return _failed(db, row, "send_not_allowed" if "not allowed" in str(exc) else "send_failed")

    row.status = OutgoingStatus.SENT.value
    row.sent_at = datetime.now(UTC)
    row.provider_message_id = message_id[:200]
    audit.record(
        db,
        "email.sent",
        user_id=user.id,
        details={"outgoing_id": str(row.id), "kind": row.kind, "demo": account.demo},
    )
    if row.kind == OutgoingKind.APPLICATION.value and row.application_id:
        app_row = db.get(Application, row.application_id)
        if app_row is not None and app_row.status not in {s.value for s in SUBMITTED}:
            # The candidate already confirmed any duplicate warning before approving.
            change_status(db, app_row, ApplicationStatus.APPLIED, source="email", force=True)
    db.commit()
    return "sent"


def _failed(db: Session, row: OutgoingEmail, code: str) -> str:
    row.status = OutgoingStatus.FAILED.value
    row.error = code
    db.commit()
    return "failed"
