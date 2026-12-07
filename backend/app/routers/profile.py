"""F1: CV upload, the candidate's review of extracted facts, and job preferences."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.cv_text import detect_type
from app.db import get_db
from app.deps import get_current_user
from app.models import (
    ConsentType,
    ContactDetails,
    CvStatus,
    CvUpload,
    FactSource,
    FactType,
    Preferences,
    ProfileFact,
    User,
)
from app.schemas import (
    CvUploadOut,
    FactIn,
    FactOut,
    FactUpdate,
    PreferencesIO,
    ProfileOut,
)
from app.sensitive import mentions_protected_status
from app.services.account import has_consent
from app.storage import Storage, get_storage, user_prefix

router = APIRouter(prefix="/profile", tags=["profile"])

PROTECTED_MESSAGE = (
    "We don't store work authorisation, immigration status or nationality. "
    "Please leave that out; you can answer those questions yourself when applying."
)

STALE_AFTER = timedelta(minutes=15)

CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def get_extraction_queue() -> Callable[[uuid.UUID], None]:
    """Hands an upload to the worker. Tests replace this to run extraction inline."""
    from app.worker import extract_cv

    return lambda upload_id: extract_cv.delay(str(upload_id))


def _upload_out(u: CvUpload) -> CvUploadOut:
    return CvUploadOut(
        id=u.id,
        file_type=u.file_type,
        status=u.status,
        error=u.error,
        created_at=u.created_at,
        processed_at=u.processed_at,
    )


def _fact_out(f: ProfileFact) -> FactOut:
    return FactOut(
        id=f.id,
        parent_id=f.parent_id,
        fact_type=f.fact_type,
        source=f.source,
        title=f.title,
        organisation=f.organisation,
        description=f.description,
        level=f.level,
        start_date=f.start_date,
        end_date=f.end_date,
        is_current=f.is_current,
        verified=f.verified,
    )


def _own_fact(db: Session, user: User, fact_id: uuid.UUID) -> ProfileFact:
    fact = db.get(ProfileFact, fact_id)
    if fact is None or fact.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fact not found")
    return fact


# --- CV upload ------------------------------------------------------------------------


@router.post("/cv", response_model=CvUploadOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_cv(
    file: UploadFile,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: Storage = Depends(get_storage),
    enqueue: Callable[[uuid.UUID], None] = Depends(get_extraction_queue),
) -> CvUploadOut:
    if not has_consent(db, user, ConsentType.CV_PROCESSING):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Turn on 'Analyse my CV' in your account permissions before uploading.",
        )
    busy = db.scalar(
        select(CvUpload).where(
            CvUpload.user_id == user.id,
            CvUpload.status.in_([CvStatus.UPLOADED.value, CvStatus.PROCESSING.value]),
            # After this long the worker has died or the task was lost: allow a new upload.
            CvUpload.created_at > datetime.now(UTC) - STALE_AFTER,
        )
    )
    if busy:
        raise HTTPException(status.HTTP_409_CONFLICT, "Your previous CV is still being read.")

    max_bytes = get_settings().cv_max_bytes
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"The file is larger than {max_bytes // (1024 * 1024)} MB.",
        )
    file_type = detect_type(data)
    if file_type is None:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Please upload a PDF or Word (.docx) file."
        )

    # Keep only the newest CV file: older ones are no longer needed (least data).
    for old in db.scalars(select(CvUpload).where(CvUpload.user_id == user.id)).all():
        storage.delete_prefix(old.storage_key)
        db.delete(old)

    upload = CvUpload(
        id=uuid.uuid4(),
        user_id=user.id,
        file_type=file_type,
        size_bytes=len(data),
        status=CvStatus.UPLOADED.value,
    )
    upload.storage_key = f"{user_prefix(user.id)}cv/{upload.id}.{file_type}"
    storage.put(upload.storage_key, data, CONTENT_TYPES[file_type])
    db.add(upload)
    audit.record(db, "cv.uploaded", user_id=user.id, details={"cv_upload_id": str(upload.id)})
    db.commit()
    db.refresh(upload)

    enqueue(upload.id)
    return _upload_out(upload)


@router.get("/cv/{upload_id}", response_model=CvUploadOut)
def get_cv_upload(
    upload_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> CvUploadOut:
    upload = db.get(CvUpload, upload_id)
    if upload is None or upload.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Upload not found")
    return _upload_out(upload)


# --- Facts ----------------------------------------------------------------------------


@router.get("", response_model=ProfileOut)
def get_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    facts = db.scalars(
        select(ProfileFact)
        .where(ProfileFact.user_id == user.id)
        .order_by(ProfileFact.fact_type, ProfileFact.position, ProfileFact.created_at)
    ).all()
    latest = db.scalar(
        select(CvUpload)
        .where(CvUpload.user_id == user.id)
        .order_by(CvUpload.created_at.desc())
        .limit(1)
    )
    verified = sum(1 for f in facts if f.verified)
    return ProfileOut(
        latest_upload=_upload_out(latest) if latest else None,
        facts=[_fact_out(f) for f in facts],
        verified_count=verified,
        pending_count=len(facts) - verified,
        demo_mode=get_settings().llm_provider == "demo",
    )


@router.post("/facts", response_model=FactOut, status_code=status.HTTP_201_CREATED)
def add_fact(body: FactIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if mentions_protected_status(body.title, body.organisation, body.description):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, PROTECTED_MESSAGE)
    if body.parent_id is not None:
        parent = _own_fact(db, user, body.parent_id)
        if body.fact_type != FactType.ACHIEVEMENT or parent.fact_type != FactType.ROLE:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Only achievements can sit under a role."
            )
    position = db.scalar(
        select(ProfileFact.position)
        .where(ProfileFact.user_id == user.id, ProfileFact.fact_type == body.fact_type.value)
        .order_by(ProfileFact.position.desc())
        .limit(1)
    )
    fact = ProfileFact(
        user_id=user.id,
        source=FactSource.MANUAL.value,
        position=(position or 0) + 1,
        verified=True,
        verified_at=datetime.now(UTC),
        **body.model_dump(exclude={"fact_type"}),
        fact_type=body.fact_type.value,
    )
    if fact.is_current:
        fact.end_date = None
    db.add(fact)
    db.flush()
    audit.record(db, "profile.fact_added", user_id=user.id, details={"fact_id": str(fact.id)})
    db.commit()
    db.refresh(fact)
    return _fact_out(fact)


@router.patch("/facts/{fact_id}", response_model=FactOut)
def update_fact(
    fact_id: uuid.UUID,
    body: FactUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fact = _own_fact(db, user, fact_id)
    changes = body.model_dump(exclude_unset=True)
    if "title" in changes and changes["title"] is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A fact needs a title.")

    merged = {k: changes.get(k, getattr(fact, k)) for k in ("title", "organisation", "description")}
    if mentions_protected_status(*merged.values()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, PROTECTED_MESSAGE)

    verified = changes.pop("verified", None)
    for key, value in changes.items():
        setattr(fact, key, value)
    if fact.is_current:
        fact.end_date = None
    if verified is not None and verified != fact.verified:
        fact.verified = verified
        fact.verified_at = datetime.now(UTC) if verified else None
    action = "profile.fact_verified" if verified else "profile.fact_updated"
    audit.record(db, action, user_id=user.id, details={"fact_id": str(fact.id)})
    db.commit()
    db.refresh(fact)
    return _fact_out(fact)


@router.delete("/facts/{fact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_fact(
    fact_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Response:
    fact = _own_fact(db, user, fact_id)
    db.delete(fact)  # achievements under a role go with it (ON DELETE CASCADE)
    audit.record(db, "profile.fact_deleted", user_id=user.id, details={"fact_id": str(fact_id)})
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Preferences ----------------------------------------------------------------------


def _preferences_out(p: Preferences | None) -> PreferencesIO:
    if p is None:
        return PreferencesIO()
    return PreferencesIO(
        target_titles=p.target_titles,
        locations=p.locations,
        work_modes=p.work_modes,
        contract_types=p.contract_types,
        work_languages=p.work_languages,
        min_salary=p.min_salary,
        salary_currency=p.salary_currency,
    )


@router.get("/preferences", response_model=PreferencesIO)
def get_preferences(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _preferences_out(db.get(Preferences, user.id))


@router.put("/preferences", response_model=PreferencesIO)
def set_preferences(
    body: PreferencesIO, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    prefs = db.get(Preferences, user.id) or Preferences(user_id=user.id)
    for key, value in body.model_dump().items():
        if isinstance(value, list):
            value = list(dict.fromkeys(value))  # drop repeats, keep order
        setattr(prefs, key, value)
    db.add(prefs)
    audit.record(db, "profile.preferences_updated", user_id=user.id)
    db.commit()
    return _preferences_out(prefs)


# --- Contact details (header of generated CVs and letters) -------------------------


class ContactIO(BaseModel):
    full_name: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=320)
    phone: str | None = Field(None, max_length=50)
    city: str | None = Field(None, max_length=100)
    links: list[str] = Field(default_factory=list, max_length=5)


def _contact_out(c: ContactDetails | None) -> ContactIO:
    if c is None:
        return ContactIO()
    return ContactIO(
        full_name=c.full_name, email=c.email, phone=c.phone, city=c.city, links=c.links
    )


@router.get("/contact", response_model=ContactIO)
def get_contact(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _contact_out(db.get(ContactDetails, user.id))


@router.put("/contact", response_model=ContactIO)
def set_contact(
    body: ContactIO, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    row = db.get(ContactDetails, user.id) or ContactDetails(user_id=user.id)
    for key, value in body.model_dump().items():
        if isinstance(value, str):
            value = value.strip() or None
        if key == "links":
            value = [v.strip()[:300] for v in value if v and v.strip()]
        setattr(row, key, value)
    db.add(row)
    audit.record(db, "profile.contact_updated", user_id=user.id)
    db.commit()
    return _contact_out(row)
