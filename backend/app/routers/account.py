from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.models import Consent, ConsentType, User
from app.schemas import ConsentIn, ConsentOut, DeleteAccountIn
from app.security import verify_password
from app.services.account import delete_account, export_user_data, latest_consents
from app.storage import Storage, get_storage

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
    body: ConsentIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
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
) -> None:
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Password is incorrect")
    delete_account(db, user, storage)
    response.delete_cookie(get_settings().session_cookie_name, path="/")
