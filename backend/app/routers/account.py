import base64

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.models import Consent, ConsentType, User
from app.schemas import (
    ChangePasswordIn,
    ConsentIn,
    ConsentOut,
    DeleteAccountIn,
    LanguageIn,
    UserOut,
)
from app.security import verify_password
from app.services.account import (
    delete_account,
    export_user_data,
    latest_consents,
    remove_cv_files,
)
from app.storage import Storage, get_storage
from app.tasks import Queue, get_queue

router = APIRouter(prefix="/account", tags=["account"])


@router.get("/consents", response_model=list[ConsentOut])
def list_consents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [
        ConsentOut(
            consent_type=c.consent_type,
            granted=c.granted,
            policy_version=c.policy_version,
            created_at=c.created_at,
        )
        for c in latest_consents(db, user).values()
    ]


@router.post("/consents", response_model=ConsentOut, status_code=status.HTTP_201_CREATED)
def set_consent(
    body: ConsentIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: Storage = Depends(get_storage),
    queue: Queue = Depends(get_queue),
):
    if body.consent_type == ConsentType.TERMS and not body.granted:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Terms cannot be withdrawn on their own. Delete the account instead.",
        )
    row = Consent(
        user_id=user.id,
        consent_type=body.consent_type.value,
        granted=body.granted,
        policy_version=get_settings().terms_version,
    )
    db.add(row)
    if body.consent_type == ConsentType.CV_PROCESSING and not body.granted:
        # Least data: without consent we have no reason to keep the CV file itself.
        # Facts stay: they are the candidate's own profile, which they can edit or delete.
        remove_cv_files(db, user, storage)
    if body.consent_type == ConsentType.GMAIL_ACCESS and not body.granted:
        # Without consent there is no Gmail access: disconnect and delete stored emails.
        from app.services.gmail import disconnect

        token = disconnect(db, user.id)
        if token:
            queue.enqueue("gmail.revoke", base64.b64encode(token).decode())
    audit.record(
        db,
        "consent.granted" if body.granted else "consent.withdrawn",
        user_id=user.id,
        details={"consent_type": body.consent_type.value},
    )
    db.commit()
    db.refresh(row)
    return ConsentOut(
        consent_type=row.consent_type,
        granted=row.granted,
        policy_version=row.policy_version,
        created_at=row.created_at,
    )


@router.get("/export")
def export_account(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: Storage = Depends(get_storage),
) -> dict:
    data = export_user_data(db, user, storage)
    audit.record(db, "account.exported", user_id=user.id)
    db.commit()
    return data


@router.post("/delete", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_account(
    body: DeleteAccountIn,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: Storage = Depends(get_storage),
    queue: Queue = Depends(get_queue),
) -> None:
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Password is incorrect")
    token = delete_account(db, user, storage)
    if token:
        queue.enqueue("gmail.revoke", base64.b64encode(token).decode())
    response.delete_cookie(get_settings().session_cookie_name, path="/")


@router.put("/language", response_model=UserOut)
def set_language(
    body: LanguageIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> UserOut:
    """The language of the interface (and, later, of generated documents by default)."""
    user.language = body.language
    audit.record(
        db, "account.language_changed", user_id=user.id, details={"language": body.language}
    )
    db.commit()
    return UserOut.of(user)


@router.put("/password", response_model=UserOut)
def update_password(
    body: ChangePasswordIn,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    """Signs out every other device; this one gets a fresh session."""
    from app.routers.auth import change_password, set_session_cookie

    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Password is incorrect")
    change_password(db, user, body.new_password)
    audit.record(db, "auth.password_changed", user_id=user.id)
    db.commit()
    set_session_cookie(response, user)
    return UserOut.of(user)
