import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.models import ConsentType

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


class ConsentIn(BaseModel):
    consent_type: ConsentType
    granted: bool


class ConsentOut(BaseModel):
    consent_type: str
    granted: bool
    policy_version: str
    created_at: datetime


class DeleteAccountIn(BaseModel):
    password: str = Field(max_length=256)
