import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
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
