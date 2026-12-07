from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.models import Consent, ConsentType, User
from app.schemas import LoginIn, SignupIn, UserOut
from app.security import create_session_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_session_cookie(response: Response, user: User) -> None:
    s = get_settings()
    response.set_cookie(
        key=s.session_cookie_name,
        value=create_session_token(user.id),
        max_age=s.jwt_ttl_minutes * 60,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
    )


def _user_out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, language=user.language, created_at=user.created_at)


@router.post("/signup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def signup(body: SignupIn, response: Response, db: Session = Depends(get_db)) -> UserOut:
    if not body.accept_terms:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You must accept the terms to sign up")

    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")

    user = User(email=email, password_hash=hash_password(body.password), language=body.language)
    db.add(user)
    db.flush()
    db.add(
        Consent(
            user_id=user.id,
            consent_type=ConsentType.TERMS.value,
            granted=True,
            policy_version=get_settings().terms_version,
        )
    )
    audit.record(db, "user.signup", user_id=user.id)
    db.commit()
    db.refresh(user)

    _set_session_cookie(response, user)
    return _user_out(user)


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)) -> UserOut:
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not verify_password(body.password, user.password_hash if user else None):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or password is incorrect")

    audit.record(db, "user.login", user_id=user.id)
    db.commit()
    _set_session_cookie(response, user)
    return _user_out(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    response.delete_cookie(get_settings().session_cookie_name, path="/")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return _user_out(user)
