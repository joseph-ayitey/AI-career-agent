import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field, StringConstraints

from app.models import ConsentType, FactType

Language = Literal["en", "es", "ca"]


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)
    language: Language = "en"
    accept_terms: bool


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=256)


class UserOut(BaseModel):
    id: uuid.UUID
    email: EmailStr
    language: str
    created_at: datetime
    email_verified: bool = False

    @classmethod
    def of(cls, user) -> "UserOut":
        return cls(
            id=user.id,
            email=user.email,
            language=user.language,
            created_at=user.created_at,
            email_verified=user.email_verified_at is not None,
        )


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=12, max_length=256)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class ConsentIn(BaseModel):
    consent_type: ConsentType
    granted: bool


class ConsentOut(BaseModel):
    consent_type: str
    granted: bool
    policy_version: str
    created_at: datetime


class LanguageIn(BaseModel):
    language: Language


class DeleteAccountIn(BaseModel):
    password: str = Field(max_length=256)


# --- Profile (F1) ---------------------------------------------------------------------

DatePart = Annotated[str, StringConstraints(pattern=r"^\d{4}(-(0[1-9]|1[0-2]))?$")]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
WorkMode = Literal["remote", "hybrid", "onsite"]
ContractType = Literal["permanent", "temporary", "freelance", "internship", "part_time"]


class CvUploadOut(BaseModel):
    id: uuid.UUID
    file_type: str
    status: str
    error: str | None
    created_at: datetime
    processed_at: datetime | None


class FactOut(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    fact_type: FactType
    source: str
    title: str
    organisation: str | None
    description: str | None
    level: str | None
    start_date: str | None
    end_date: str | None
    is_current: bool
    verified: bool


class FactIn(BaseModel):
    """A fact the candidate adds by hand. It counts as verified: they wrote it."""

    fact_type: FactType
    parent_id: uuid.UUID | None = None
    title: Short
    organisation: Annotated[str, StringConstraints(max_length=300)] | None = None
    description: Annotated[str, StringConstraints(max_length=5000)] | None = None
    level: Annotated[str, StringConstraints(max_length=50)] | None = None
    start_date: DatePart | None = None
    end_date: DatePart | None = None
    is_current: bool = False


class FactUpdate(BaseModel):
    """Only the fields sent are changed. Send verified=true to confirm a fact."""

    title: Short | None = None
    organisation: Annotated[str, StringConstraints(max_length=300)] | None = None
    description: Annotated[str, StringConstraints(max_length=5000)] | None = None
    level: Annotated[str, StringConstraints(max_length=50)] | None = None
    start_date: DatePart | None = None
    end_date: DatePart | None = None
    is_current: bool | None = None
    verified: bool | None = None


class ProfileOut(BaseModel):
    latest_upload: CvUploadOut | None
    facts: list[FactOut]
    verified_count: int
    pending_count: int
    demo_mode: bool = False  # LLM_PROVIDER=demo: CV reading returns an example profile


class PreferencesIO(BaseModel):
    target_titles: list[Short] = Field(default_factory=list, max_length=20)
    locations: list[Short] = Field(default_factory=list, max_length=20)
    work_modes: list[WorkMode] = Field(default_factory=list)
    contract_types: list[ContractType] = Field(default_factory=list)
    work_languages: list[Short] = Field(default_factory=list, max_length=10)
    min_salary: int | None = Field(None, ge=0, le=10_000_000)
    salary_currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "EUR"
