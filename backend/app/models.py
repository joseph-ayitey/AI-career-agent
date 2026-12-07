import enum
import uuid
from datetime import datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class ConsentType(enum.StrEnum):
    """What a user can consent to. Each grant or withdrawal is stored as a new row."""

    TERMS = "terms"  # terms of use + privacy notice, required at signup
    CV_PROCESSING = "cv_processing"  # analysing the uploaded CV with an LLM
    GMAIL_ACCESS = "gmail_access"  # read-only access to recruitment emails


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    language: Mapped[str] = mapped_column(String(5), default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Sessions issued before this moment stop working (set when the password changes).
    password_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    consents: Mapped[list["Consent"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    # Profile tables cascade at database level (ON DELETE CASCADE).


class Consent(Base):
    __tablename__ = "consents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    consent_type: Mapped[str] = mapped_column(String(50))
    granted: Mapped[bool] = mapped_column(Boolean)
    policy_version: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped[User] = relationship(back_populates="consents")


class AuditLog(Base):
    """Every agent action and LLM call.

    When a user deletes their account, their rows are kept for cost accounting but
    anonymised: user_id becomes NULL and details are cleared (see services/account.py).
    """

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    action: Mapped[str] = mapped_column(String(100), index=True)
    details: Mapped[dict] = mapped_column(JSONB, default=dict)

    llm_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class CvStatus(enum.StrEnum):
    UPLOADED = "uploaded"  # stored, waiting for the worker
    PROCESSING = "processing"
    EXTRACTED = "extracted"  # facts created, waiting for the candidate to review
    FAILED = "failed"


class FactType(enum.StrEnum):
    ROLE = "role"
    EDUCATION = "education"
    SKILL = "skill"
    CERTIFICATION = "certification"
    LANGUAGE = "language"
    ACHIEVEMENT = "achievement"


class FactSource(enum.StrEnum):
    CV = "cv"  # extracted by the LLM, must be verified before use
    MANUAL = "manual"  # typed by the candidate


class CvUpload(Base):
    __tablename__ = "cv_uploads"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    storage_key: Mapped[str] = mapped_column(String(500))
    file_type: Mapped[str] = mapped_column(String(10))  # "pdf" or "docx"
    size_bytes: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default=CvStatus.UPLOADED.value)
    # Short machine label only (e.g. "unreadable_file"); never CV content.
    error: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProfileFact(Base):
    """One verifiable statement about the candidate.

    Generated documents may only cite facts with verified = true (spec rule 1).
    Work authorisation and immigration status are never stored here.
    """

    __tablename__ = "profile_facts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    cv_upload_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cv_uploads.id", ondelete="SET NULL"), nullable=True
    )
    # An achievement can belong to a role.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("profile_facts.id", ondelete="CASCADE"), nullable=True
    )
    fact_type: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(10))

    # Main line: job title, qualification, skill, certificate, language or achievement.
    title: Mapped[str] = mapped_column(String(500))
    # Employer, institution or issuer.
    organisation: Mapped[str | None] = mapped_column(String(300), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Language level, e.g. "C1" or "native".
    level: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # CVs often give only a year or month: "YYYY" or "YYYY-MM".
    start_date: Mapped[str | None] = mapped_column(String(7), nullable=True)
    end_date: Mapped[str | None] = mapped_column(String(7), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer, default=0)  # order within its type

    verified: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Preferences(Base):
    """What the candidate is looking for. The salary floor is used for filtering only
    and is never written into generated documents."""

    __tablename__ = "preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    target_titles: Mapped[list] = mapped_column(JSONB, default=list)
    locations: Mapped[list] = mapped_column(JSONB, default=list)
    work_modes: Mapped[list] = mapped_column(JSONB, default=list)
    contract_types: Mapped[list] = mapped_column(JSONB, default=list)
    work_languages: Mapped[list] = mapped_column(JSONB, default=list)
    min_salary: Mapped[int | None] = mapped_column(Integer, nullable=True)  # yearly, gross
    salary_currency: Mapped[str] = mapped_column(String(3), default="EUR")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ContactDetails(Base):
    """Name and contact lines printed at the top of generated CVs and letters.

    Typed by the candidate; never sent to the scoring step. Not a claim: the claim check
    covers what the documents say about experience, not the header.
    """

    __tablename__ = "contact_details"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    full_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    links: Mapped[list] = mapped_column(JSONB, default=list)  # portfolio, GitHub, LinkedIn
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# --- F2: job discovery --------------------------------------------------------------

EMBEDDING_DIM = 256


class JobSource(Base):
    """One configured feed, e.g. one company's Greenhouse board. Switch off with
    enabled = false: no release needed (spec, risks table)."""

    __tablename__ = "job_sources"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)  # "greenhouse:typeform"
    kind: Mapped[str] = mapped_column(String(30))  # adapter name
    name: Mapped[str] = mapped_column(String(200))
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Job(Base):
    """A normalised listing, shared across users and deduplicated.

    A job a candidate pasted in (manual add) has owner_user_id set and is visible only
    to them.
    """

    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(300))
    company: Mapped[str] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(300), nullable=True)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    work_mode: Mapped[str | None] = mapped_column(String(10), nullable=True)
    contract_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    language: Mapped[str | None] = mapped_column(String(5), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    salary_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(400), index=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    links: Mapped[list["JobLink"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", passive_deletes=True
    )


class JobLink(Base):
    """Where a job was seen. Merged duplicates keep every link (spec F2)."""

    __tablename__ = "job_links"
    __table_args__ = (UniqueConstraint("source_id", "external_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[str] = mapped_column(String(120))  # JobSource.id, or "manual"
    external_id: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    apply_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    job: Mapped[Job] = relationship(back_populates="links")


class JobImport(Base):
    """A job the candidate pasted or linked (manual add). Parsed in the worker, because
    only workers call outside services; the screen polls this row."""

    __tablename__ = "job_imports"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|done|failed
    error: Mapped[str | None] = mapped_column(String(50), nullable=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- F3: matching -------------------------------------------------------------------


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("user_id", "job_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    similarity: Mapped[float] = mapped_column(Float, default=0.0)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None: not assessed yet
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # [{"requirement", "essential", "status": met|partial|missing, "explanation", "fact_ids"}]
    requirements: Mapped[list] = mapped_column(JSONB, default=list)
    deal_breakers: Mapped[list] = mapped_column(JSONB, default=list)
    essential_missing: Mapped[bool] = mapped_column(Boolean, default=False)
    feedback: Mapped[str | None] = mapped_column(String(10), nullable=True)  # good | wrong
    feedback_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False)
    profile_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- F6: applications (tracker) -----------------------------------------------------


class ApplicationStatus(enum.StrEnum):
    SAVED = "saved"
    PREPARING = "preparing"
    APPLIED = "applied"
    RESPONSE = "response"
    INTERVIEW = "interview"
    OFFER = "offer"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("user_id", "job_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default=ApplicationStatus.SAVED.value)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    events: Mapped[list["ApplicationEvent"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, order_by="ApplicationEvent.id"
    )


class ApplicationEvent(Base):
    """Status history with dates, for the pilot metrics (spec F6)."""

    __tablename__ = "application_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(20), default="user")  # user | email
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- F4: documents and claims -------------------------------------------------------


class DocumentKind(enum.StrEnum):
    CV = "cv"
    COVER_LETTER = "cover_letter"


class DocumentStatus(enum.StrEnum):
    GENERATING = "generating"
    CHECKING = "checking"  # claim check running
    NEEDS_FIXES = "needs_fixes"  # at least one unsupported claim: export blocked
    READY = "ready"  # every claim supported
    EXPORTED = "exported"  # immutable from here; edits make a new version
    FAILED = "failed"


class Document(Base):
    """A generated CV or cover letter, saved against the job it was made for.

    `blocks` is the document: [{"kind": heading|line|paragraph|bullet, "text", "checked",
    "fact_ids"}]. Blocks with checked = false are header lines (name, contact) that the
    claim check skips; role title/organisation/date lines are built by code from a fact.
    """

    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    version: Mapped[int] = mapped_column(Integer, default=1)
    language: Mapped[str] = mapped_column(String(5), default="en")
    status: Mapped[str] = mapped_column(String(20), default=DocumentStatus.GENERATING.value)
    error: Mapped[str | None] = mapped_column(String(50), nullable=True)
    blocks: Mapped[list] = mapped_column(JSONB, default=list)
    pdf_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    docx_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    exported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    edit_level: Mapped[str | None] = mapped_column(String(10), nullable=True)  # none|light|heavy
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    claims: Mapped[list["Claim"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, order_by="Claim.id"
    )


class ClaimStatus(enum.StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"


class Claim(Base):
    """One sentence of a document and the verified facts behind it. Unsupported claims
    block export (spec F4)."""

    __tablename__ = "claims"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    block_index: Mapped[int] = mapped_column(Integer)
    sentence_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    fact_ids: Mapped[list] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(20))
    # Why unsupported: no_source | unknown_fact | number_not_in_facts | not_checked
    reason: Mapped[str | None] = mapped_column(String(40), nullable=True)


# --- F5: application pack -----------------------------------------------------------


class ScreeningAnswer(Base):
    __tablename__ = "screening_answers"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    question: Mapped[str] = mapped_column(String(1000))
    # Sensitive questions get no draft, ever (spec F5). Category says why.
    sensitive_category: Mapped[str | None] = mapped_column(String(30), nullable=True)
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    fact_ids: Mapped[list] = mapped_column(JSONB, default=list)
    # drafted | no_facts (nothing in the profile to answer from) | sensitive | pending
    state: Mapped[str] = mapped_column(String(20), default="pending")
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- F7: Gmail ----------------------------------------------------------------------


class GmailAccount(Base):
    """Read-only Gmail connection. The refresh token is encrypted with its own key
    (GMAIL_TOKEN_KEY), separate from every other secret (spec, data model)."""

    __tablename__ = "gmail_accounts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    google_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    token_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    demo: Mapped[bool] = mapped_column(Boolean, default=False)
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # True only when the candidate also granted gmail.send (approve-and-send).
    can_send: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class EmailCategory(enum.StrEnum):
    ACKNOWLEDGEMENT = "acknowledgement"
    REJECTION = "rejection"
    INTERVIEW_INVITE = "interview_invite"
    INFORMATION_REQUEST = "information_request"
    RECRUITER_OUTREACH = "recruiter_outreach"
    OTHER = "other"


class Email(Base):
    """Only emails that match a tracked company or recruiting keywords are stored, and
    only a short excerpt. Deleted when Gmail is disconnected."""

    __tablename__ = "emails"
    __table_args__ = (UniqueConstraint("user_id", "gmail_message_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    gmail_message_id: Mapped[str] = mapped_column(String(100))
    thread_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True
    )
    sender: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(500))
    snippet: Mapped[str] = mapped_column(String(600))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    category: Mapped[str] = mapped_column(String(30))
    user_category: Mapped[str | None] = mapped_column(String(30), nullable=True)  # correction
    suggested_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    suggestion_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    draft_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    # RFC 822 Message-ID, so a reply lands in the same conversation.
    rfc_message_id: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuthTokenPurpose(enum.StrEnum):
    VERIFY_EMAIL = "verify_email"
    RESET_PASSWORD = "reset_password"


class AuthToken(Base):
    """One-time links sent by email. Only a hash of the token is stored."""

    __tablename__ = "auth_tokens"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    purpose: Mapped[str] = mapped_column(String(30))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutgoingKind(enum.StrEnum):
    REPLY = "reply"
    APPLICATION = "application"


class OutgoingStatus(enum.StrEnum):
    DRAFT = "draft"
    QUEUED = "queued"  # approved by the candidate, waiting for the worker
    SENT = "sent"
    FAILED = "failed"


class OutgoingEmail(Base):
    """An email the candidate approved to be sent from their own mailbox. Nothing is
    sent without an explicit approval of the final text. Deleted with the mailbox."""

    __tablename__ = "outgoing_emails"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20))
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True
    )
    reply_to_email_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("emails.id", ondelete="SET NULL"), nullable=True
    )
    to_address: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    document_ids: Mapped[list] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(20), default=OutgoingStatus.DRAFT.value)
    error: Mapped[str | None] = mapped_column(String(100), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


Index("ix_jobs_active", Job.closed_at, Job.last_seen_at)
