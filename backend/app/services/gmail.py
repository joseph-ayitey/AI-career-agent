"""Gmail sorting and reply drafts (spec F7). Runs in the worker.

- Reading: gmail.readonly. Sending (approve-and-send, services/outbox.py) adds
  gmail.send, only when GMAIL_ALLOW_SEND is on. No other scope is ever accepted.
- Only emails that match a tracked company or recruiting keywords are processed. The
  rest are skipped from their sender, subject and preview alone and never stored.
- For a matched email only the sender, subject and a short preview are stored; the body
  is read in memory to classify it and draft a reply, then dropped.
- The app never sends on its own. A draft goes out only after the candidate approves
  its final text, from their own mailbox.
- Disconnecting deletes all stored email data and revokes the token at Google.
"""

import base64
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from urllib.parse import urlencode

import httpx
import jwt
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.crypto import decrypt_token, encrypt_token
from app.embeddings import strip_accents
from app.jobs.normalise import norm_company
from app.llm import LLMClient, LLMOutputError
from app.llm.providers import LLMNotConfiguredError, LLMRefusalError, LLMUnavailableError
from app.llm.tags import wrap
from app.models import (
    Application,
    ApplicationStatus,
    Email,
    EmailCategory,
    GmailAccount,
    Job,
    OutgoingEmail,
    User,
)
from app.services.account import verified_facts
from app.services.budget import budget_exhausted
from app.services.profile_data import fact_payload
from app.services.tracker import is_forward

log = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"


def requested_scopes() -> set[str]:
    return {SCOPE, SEND_SCOPE} if get_settings().gmail_allow_send else {SCOPE}


AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
MAX_PER_SYNC = 30

CLASSIFY_PROMPT_ID, CLASSIFY_VERSION = "email.classify", 1
REPLY_PROMPT_ID, REPLY_VERSION = "email.reply", 1

KEYWORDS = [
    # en
    "application",
    "applying",
    "applied",
    "interview",
    "recruiter",
    "recruiting",
    "hiring",
    "vacancy",
    "position",
    "candidate",
    "job offer",
    "your cv",
    "your resume",
    "assessment",
    # es
    "candidatura",
    "entrevista",
    "proceso de selección",
    "proceso de seleccion",
    "vacante",
    "oferta de empleo",
    "oferta de trabajo",
    "puesto",
    "inscripción",
    "currículum",
    "curriculum",
    "selección",
    "seleccion",
    # ca
    "procés de selecció",
    "proces de seleccio",
    "oferta de feina",
    "lloc de treball",
]

CLASSIFY_SYSTEM = """You sort a job seeker's emails about their job search. Choose one \
category:
- acknowledgement: confirms an application was received.
- rejection: the application will not go forward.
- interview_invite: invites them to an interview, call or assessment, or asks to schedule one.
- information_request: asks them for documents, details or answers to continue.
- recruiter_outreach: a recruiter or company contacting them about a role they did not \
apply to.
- other: anything else, including newsletters and job alerts.
If the email is about one of the tracked applications, give its id in application_id \
(only ids from the list), else null. company: the employer named in the email, or null."""

REPLY_SYSTEM = """You draft a short reply to a recruiting email for a job seeker. The \
candidate will copy and edit it; it is never sent automatically.

- Reply in the language of the email. Polite, warm, brief (under 120 words).
- For an interview invite: thank them and say they would be glad to attend; put the \
candidate's availability as a placeholder like [your available days and times]. Never \
pick a time.
- For an information request: answer only from the verified facts given; for anything \
the facts do not cover, leave a placeholder in [square brackets].
- Never state or promise salary, start dates, nationality, immigration or work \
authorisation, health or family details. Leave those for the candidate.
- No subject line. Sign off with [your name]."""


class EmailClassification(BaseModel):
    category: Literal[
        "acknowledgement",
        "rejection",
        "interview_invite",
        "information_request",
        "recruiter_outreach",
        "other",
    ]
    application_id: str | None = None
    company: str | None = None


class EmailReply(BaseModel):
    reply: str


SUGGESTIONS = {
    EmailCategory.ACKNOWLEDGEMENT: ApplicationStatus.APPLIED,
    EmailCategory.REJECTION: ApplicationStatus.REJECTED,
    EmailCategory.INTERVIEW_INVITE: ApplicationStatus.INTERVIEW,
    EmailCategory.INFORMATION_REQUEST: ApplicationStatus.RESPONSE,
}


@dataclass
class MessageMeta:
    id: str
    thread_id: str | None
    sender: str
    subject: str
    snippet: str
    received_at: datetime | None
    rfc_message_id: str | None = None


class Mailbox(Protocol):
    def search(self, query: str, after: datetime | None) -> list[MessageMeta]: ...
    def body(self, message_id: str) -> str: ...


class GmailError(Exception):
    pass


# --- OAuth --------------------------------------------------------------------------


def google_configured() -> bool:
    s = get_settings()
    return bool(s.google_client_id and s.google_client_secret and s.gmail_token_key)


def make_state(user_id: uuid.UUID) -> str:
    s = get_settings()
    return jwt.encode(
        {"sub": str(user_id), "purpose": "gmail", "exp": datetime.now(UTC) + timedelta(minutes=10)},
        s.jwt_secret,
        algorithm="HS256",
    )


def read_state(state: str) -> uuid.UUID | None:
    try:
        data = jwt.decode(state, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    if data.get("purpose") != "gmail":
        return None
    return uuid.UUID(data["sub"])


def auth_url(user_id: uuid.UUID) -> str:
    s = get_settings()
    params = {
        "client_id": s.google_client_id,
        "redirect_uri": s.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(sorted(requested_scopes())),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "false",
        "state": make_state(user_id),
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _post(url: str, data: dict) -> dict:
    try:
        resp = httpx.post(url, data=data, timeout=20.0)
    except httpx.HTTPError as exc:
        raise GmailError(f"network error: {type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise GmailError(f"Google answered HTTP {resp.status_code}")
    return resp.json()


def connect_with_code(db: Session, user_id: uuid.UUID, code: str) -> None:
    s = get_settings()
    tokens = _post(
        TOKEN_URL,
        {
            "code": code,
            "client_id": s.google_client_id,
            "client_secret": s.google_client_secret,
            "redirect_uri": s.google_redirect_uri,
            "grant_type": "authorization_code",
        },
    )
    granted = set((tokens.get("scope") or "").split())
    if SCOPE not in granted or not granted <= requested_scopes():
        # Least access: anything beyond what we asked for is refused and revoked at once.
        revoke(tokens.get("refresh_token") or tokens.get("access_token"))
        raise GmailError("unexpected scopes granted")
    refresh = tokens.get("refresh_token")
    if not refresh:
        raise GmailError("no refresh token returned")
    api = GmailApi(tokens["access_token"])
    profile = api.get(f"{API}/profile")
    account = db.get(GmailAccount, user_id) or GmailAccount(user_id=user_id)
    account.google_email = profile.get("emailAddress")
    account.token_encrypted = encrypt_token(refresh)
    account.demo = False
    account.can_send = SEND_SCOPE in granted
    account.last_error = None
    db.add(account)
    audit.record(db, "gmail.connected", user_id=user_id)
    db.commit()


def access_token(account: GmailAccount) -> str:
    s = get_settings()
    refresh = decrypt_token(account.token_encrypted) if account.token_encrypted else None
    if not refresh:
        raise GmailError("token unavailable")
    tokens = _post(
        TOKEN_URL,
        {
            "refresh_token": refresh,
            "client_id": s.google_client_id,
            "client_secret": s.google_client_secret,
            "grant_type": "refresh_token",
        },
    )
    return tokens["access_token"]


def revoke(token: str | None) -> None:
    if not token:
        return
    try:
        httpx.post(REVOKE_URL, params={"token": token}, timeout=10.0)
    except httpx.HTTPError:
        log.warning("Could not reach Google to revoke a Gmail token")


# --- Mailboxes ----------------------------------------------------------------------


def _header(headers: list[dict], name: str) -> str:
    return next((h["value"] for h in headers if h.get("name", "").lower() == name.lower()), "")


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")


def _plain_text(payload: dict) -> str:
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return _decode(payload["body"]["data"])
    for part in payload.get("parts") or []:
        text = _plain_text(part)
        if text:
            return text
    if payload.get("mimeType") == "text/html" and payload.get("body", {}).get("data"):
        from app.jobs.normalise import html_to_text

        return html_to_text(_decode(payload["body"]["data"]))
    return ""


class GmailApi:
    def __init__(self, token: str, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(timeout=20.0)
        self.headers = {"Authorization": f"Bearer {token}"}

    def get(self, url: str, params=None) -> dict:
        try:
            resp = self.client.get(url, params=params, headers=self.headers)
        except httpx.HTTPError as exc:
            raise GmailError(f"network error: {type(exc).__name__}") from exc
        if resp.status_code == 429:
            raise GmailError("rate limited")
        if resp.status_code >= 400:
            raise GmailError(f"Gmail answered HTTP {resp.status_code}")
        return resp.json()

    def search(self, query: str, after: datetime | None) -> list[MessageMeta]:
        q = query + (f" after:{int(after.timestamp())}" if after else "")
        listing = self.get(f"{API}/messages", {"q": q, "maxResults": 50})
        out = []
        for item in listing.get("messages", []):
            m = self.get(
                f"{API}/messages/{item['id']}",
                [
                    ("format", "metadata"),
                    ("metadataHeaders", "From"),
                    ("metadataHeaders", "Subject"),
                    ("metadataHeaders", "Message-ID"),
                ],
            )
            headers = m.get("payload", {}).get("headers", [])
            received = int(m.get("internalDate", "0")) / 1000
            out.append(
                MessageMeta(
                    id=m["id"],
                    thread_id=m.get("threadId"),
                    sender=_header(headers, "From"),
                    subject=_header(headers, "Subject"),
                    snippet=m.get("snippet", ""),
                    received_at=datetime.fromtimestamp(received, tz=UTC) if received else None,
                    rfc_message_id=_header(headers, "Message-ID") or None,
                )
            )
            time.sleep(0.05)  # stay well under Gmail's per-user quota
        return out

    def body(self, message_id: str) -> str:
        m = self.get(f"{API}/messages/{message_id}", {"format": "full"})
        return _plain_text(m.get("payload", {}))


class DemoMailbox:
    """Invented emails about the candidate's own tracked applications, plus one job
    alert newsletter that the filter must skip. Used when no Google client is set up."""

    def __init__(self, apps: list[tuple[Application, Job]]) -> None:
        self.messages: dict[str, tuple[MessageMeta, str]] = {}
        now = datetime.now(UTC)
        templates = [
            (
                "ack",
                "Thank you for your application: {title}",
                "Hi, thank you for applying for the {title} position at {company}. We have "
                "received your application and our team will review it in the coming days.",
            ),
            (
                "invite",
                "Interview invitation – {title}",
                "Hello, thanks for your interest in {company}. We would like to invite you to a "
                "30-minute video interview for the {title} role. Could you share a few times that "
                "suit you next week?",
            ),
            (
                "info",
                "Next step for your {title} application",
                "Hi, to continue with your application for {title} at {company}, could you tell "
                "us which of your past roles involved leading a team, and send two references?",
            ),
            (
                "reject",
                "Update on your application – {company}",
                "Dear candidate, thank you for your time. After careful review we have decided "
                "not to move forward with your application for {title}. We wish you the best.",
            ),
        ]
        sent = [(a, j) for a, j in apps if a.status != ApplicationStatus.SAVED.value] or apps
        for i, (app_row, job) in enumerate(sent[:4]):
            key, subject, text = templates[i % len(templates)]
            slug = re.sub(r"[^a-z0-9]+", "", strip_accents(job.company.lower()))[:20] or "company"
            self._add(
                f"demo-{app_row.id}-{key}",
                f"{job.company} Careers <careers@{slug}.example>",
                subject.format(title=job.title, company=job.company),
                text.format(title=job.title, company=job.company),
                now - timedelta(hours=6 * (i + 1)),
            )
        self._add(
            "demo-outreach",
            "Talent Partner <talent@harbourrecruit.example>",
            "A role that could suit you",
            "Hi! I'm a recruiter at Harbour Recruitment (demo). We are hiring for an operations "
            "role in Barcelona and your profile caught my eye. Would you be open to a chat?",
            now - timedelta(days=1),
        )
        self._add(
            "demo-newsletter",
            "Weekly Deals <news@shopping.example>",
            "Your weekly deals are here",
            "Save 20% on headphones this week only.",
            now - timedelta(days=2),
        )

    def _add(self, mid: str, sender: str, subject: str, body: str, when: datetime) -> None:
        meta = MessageMeta(mid, mid, sender, subject, body[:200], when, f"<{mid}@demo.example>")
        self.messages[mid] = (meta, body)

    def search(self, query: str, after: datetime | None) -> list[MessageMeta]:
        return [m for m, _ in self.messages.values()]

    def body(self, message_id: str) -> str:
        return self.messages[message_id][1]


# --- Filtering, classification, drafts ----------------------------------------------


def search_query(companies: list[str]) -> str:
    days = get_settings().gmail_lookback_days
    terms = [f'"{k}"' if " " in k else k for k in KEYWORDS[:14]] + [
        f'"{c}"' if " " in c else c for c in companies[:20]
    ]
    return f"newer_than:{days}d -category:promotions -category:social ({' OR '.join(terms)})"


def _norm(text: str) -> str:
    return strip_accents(text.lower())


def company_key(company: str) -> str:
    """Company name for matching emails: bracketed notes like "(Spain)" dropped."""
    return norm_company(re.sub(r"\(.*?\)", " ", company))


def matches_job_search(meta: MessageMeta, companies: list[str]) -> bool:
    """The filter that decides what is stored. Runs on sender, subject and preview only."""
    text = _norm(f"{meta.sender} {meta.subject} {meta.snippet}")
    for company in companies:
        name = company_key(company)
        if name and re.search(rf"\b{re.escape(name)}\b", text.replace("-", " ")):
            return True
        squashed = name.replace(" ", "")
        if len(squashed) >= 4 and squashed in re.sub(r"[^a-z0-9]", "", _norm(meta.sender)):
            return True
    return any(re.search(rf"\b{re.escape(_norm(k))}\b", text) for k in KEYWORDS)


def _tracked(db: Session, user_id) -> list[tuple[Application, Job]]:
    return list(
        db.execute(
            select(Application, Job)
            .join(Job, Job.id == Application.job_id)
            .where(Application.user_id == user_id)
        ).all()
    )


def _link_by_company(meta: MessageMeta, apps: list[tuple[Application, Job]]) -> Application | None:
    text = _norm(f"{meta.sender} {meta.subject}")
    for app_row, job in apps:
        name = company_key(job.company)
        if name and (name in text or name.replace(" ", "") in text.replace(" ", "")):
            return app_row
    return None


def mailbox_for(db: Session, account: GmailAccount) -> Mailbox:
    if account.demo:
        return DemoMailbox(_tracked(db, account.user_id))
    return GmailApi(access_token(account))


def sync_account(
    db: Session, llm: LLMClient, user_id: uuid.UUID, mailbox: Mailbox | None = None
) -> dict:
    account = db.get(GmailAccount, user_id)
    if account is None:
        return {"status": "not_connected"}
    user = db.get(User, user_id)
    apps = _tracked(db, user_id)
    companies = list(dict.fromkeys(j.company for _, j in apps))
    try:
        box = mailbox or mailbox_for(db, account)
        metas = box.search(
            search_query(companies),
            account.last_sync_at - timedelta(days=1) if account.last_sync_at else None,
        )
    except GmailError as exc:
        account.last_error = str(exc)[:100]
        db.commit()
        return {"status": "error"}

    known = set(db.scalars(select(Email.gmail_message_id).where(Email.user_id == user_id)))
    skipped = stored = 0
    app_by_id = {str(a.id): (a, j) for a, j in apps}
    for meta in metas:
        if meta.id in known:
            continue
        if not matches_job_search(meta, companies):
            skipped += 1  # never stored
            continue
        if stored >= MAX_PER_SYNC or budget_exhausted(db):
            break
        try:
            body = box.body(meta.id)
            email = classify_and_store(db, llm, user, meta, body, apps, app_by_id)
            if email is not None:
                stored += 1
        except (LLMOutputError, LLMRefusalError):
            db.rollback()
        except (LLMNotConfiguredError, LLMUnavailableError):
            db.rollback()
            account = db.get(GmailAccount, user_id)
            account.last_error = "llm_not_available"
            db.commit()
            return {"status": "llm_error", "stored": stored}
        except GmailError as exc:
            db.rollback()
            account = db.get(GmailAccount, user_id)
            account.last_error = str(exc)[:100]
            db.commit()
            return {"status": "error", "stored": stored}

    account = db.get(GmailAccount, user_id)
    account.last_sync_at = datetime.now(UTC)
    account.last_error = None
    audit.record(db, "gmail.sync", user_id=user_id, details={"stored": stored, "skipped": skipped})
    db.commit()
    return {"status": "done", "stored": stored, "skipped": skipped}


def classify_and_store(db, llm, user, meta, body, apps, app_by_id) -> Email | None:
    s = get_settings()
    email_payload = {"from": meta.sender, "subject": meta.subject, "body": body[:6000]}
    tracked = [{"id": str(a.id), "company": j.company, "title": j.title} for a, j in apps]
    result = llm.complete(
        db,
        prompt_id=CLASSIFY_PROMPT_ID,
        prompt_version=CLASSIFY_VERSION,
        model=s.llm_model_email_classification,
        system=CLASSIFY_SYSTEM,
        user_message=wrap("tracked_applications", tracked) + "\n\n" + wrap("email", email_payload),
        user_id=user.id,
        schema=EmailClassification,
        max_tokens=1000,
    ).parsed

    linked = app_by_id.get(result.application_id or "", (None, None))[0] or _link_by_company(
        meta, apps
    )
    category = EmailCategory(result.category)
    suggested = SUGGESTIONS.get(category)
    suggestion = None
    if linked is not None and suggested is not None and is_forward(linked.status, suggested.value):
        suggestion = suggested.value

    draft = None
    if category in (EmailCategory.INTERVIEW_INVITE, EmailCategory.INFORMATION_REQUEST):
        draft = llm.complete(
            db,
            prompt_id=REPLY_PROMPT_ID,
            prompt_version=REPLY_VERSION,
            model=s.llm_model_email_reply,
            system=REPLY_SYSTEM,
            user_message=wrap("candidate_facts", fact_payload(verified_facts(db, user)))
            + "\n\n"
            + wrap("category", category.value)
            + "\n\n"
            + wrap("email", email_payload),
            user_id=user.id,
            schema=EmailReply,
            max_tokens=1500,
        ).parsed.reply.strip()

    email = Email(
        user_id=user.id,
        gmail_message_id=meta.id,
        thread_id=meta.thread_id,
        application_id=linked.id if linked else None,
        sender=meta.sender[:320],
        subject=meta.subject[:500],
        snippet=meta.snippet[:600],
        received_at=meta.received_at,
        category=category.value,
        suggested_status=suggestion,
        suggestion_state="pending" if suggestion else None,
        draft_reply=draft,
        rfc_message_id=(meta.rfc_message_id or "")[:500] or None,
    )
    db.add(email)
    db.commit()
    return email


def disconnect(db: Session, user_id: uuid.UUID) -> bytes | None:
    """Delete all stored email data and the connection. Returns the encrypted token so
    the worker can revoke it at Google."""
    account = db.get(GmailAccount, user_id)
    token = account.token_encrypted if account and not account.demo else None
    for row in db.scalars(select(OutgoingEmail).where(OutgoingEmail.user_id == user_id)):
        db.delete(row)
    for email in db.scalars(select(Email).where(Email.user_id == user_id)):
        db.delete(email)
    if account is not None:
        db.delete(account)
    audit.record(db, "gmail.disconnected", user_id=user_id)
    db.commit()
    return token


def revoke_encrypted(blob_b64: str) -> None:
    token = decrypt_token(base64.b64decode(blob_b64))
    revoke(token)
