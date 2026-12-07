from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.models import AuthTokenPurpose, Consent, ConsentType, User
from app.ratelimit import Limiter, client_ip, get_limiter
from app.schemas import (
    ForgotPasswordIn,
    LoginIn,
    ResetPasswordIn,
    SignupIn,
    TokenIn,
    UserOut,
)
from app.security import create_session_token, hash_password, verify_password
from app.services.auth_email import consume
from app.tasks import Queue, get_queue

router = APIRouter(prefix="/auth", tags=["auth"])

MINUTE, HOUR = 60, 3600


def _too_many() -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        {"code": "too_many_attempts", "message": "Too many attempts. Please wait and try again."},
    )


def set_session_cookie(response: Response, user: User) -> None:
    s = get_settings()
    response.set_cookie(
        key=s.session_cookie_name,
        value=create_session_token(user.id, user.password_changed_at),
        max_age=s.jwt_ttl_minutes * 60,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.post("/signup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def signup(
    body: SignupIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    limiter: Limiter = Depends(get_limiter),
    queue: Queue = Depends(get_queue),
) -> UserOut:
    if not body.accept_terms:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You must accept the terms to sign up")
    if not limiter.hit(f"signup:ip:{client_ip(request)}", 10, HOUR):
        raise _too_many()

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

    queue.enqueue("mail.verify", str(user.id))
    set_session_cookie(response, user)
    return UserOut.of(user)


@router.post("/login", response_model=UserOut)
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    limiter: Limiter = Depends(get_limiter),
) -> UserOut:
    email = body.email.lower()
    # Per account (slows guessing one password) and per address (slows trying many).
    if not limiter.hit(f"login:email:{email}", 10, 15 * MINUTE) or not limiter.hit(
        f"login:ip:{client_ip(request)}", 50, 15 * MINUTE
    ):
        raise _too_many()
    user = db.scalar(select(User).where(User.email == email))
    if not verify_password(body.password, user.password_hash if user else None):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or password is incorrect")

    audit.record(db, "user.login", user_id=user.id)
    db.commit()
    set_session_cookie(response, user)
    return UserOut.of(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    response.delete_cookie(get_settings().session_cookie_name, path="/")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.of(user)


# --- Email verification -------------------------------------------------------------


@router.post("/verify-email", response_model=UserOut)
def verify_email(body: TokenIn, db: Session = Depends(get_db)) -> UserOut:
    user = consume(db, body.token, AuthTokenPurpose.VERIFY_EMAIL)
    if user is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {"code": "invalid_token", "message": "This link is invalid or has expired."},
        )
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(UTC)
        audit.record(db, "auth.email_verified", user_id=user.id)
    db.commit()
    return UserOut.of(user)


@router.post("/resend-verification", status_code=status.HTTP_202_ACCEPTED)
def resend_verification(
    user: User = Depends(get_current_user),
    limiter: Limiter = Depends(get_limiter),
    queue: Queue = Depends(get_queue),
) -> dict:
    if user.email_verified_at is not None:
        return {"queued": False}
    if not limiter.hit(f"verify:user:{user.id}", 3, HOUR):
        raise _too_many()
    queue.enqueue("mail.verify", str(user.id))
    return {"queued": True}


# --- Password reset -----------------------------------------------------------------


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(
    body: ForgotPasswordIn,
    request: Request,
    db: Session = Depends(get_db),
    limiter: Limiter = Depends(get_limiter),
    queue: Queue = Depends(get_queue),
) -> dict:
    """Same answer whether or not the account exists, so emails can't be probed."""
    email = body.email.lower()
    if not limiter.hit(f"forgot:ip:{client_ip(request)}", 10, HOUR):
        raise _too_many()
    user = db.scalar(select(User).where(User.email == email))
    if user is not None and limiter.hit(f"forgot:email:{email}", 3, HOUR):
        queue.enqueue("mail.reset", str(user.id))
    return {"queued": True}


@router.post("/reset-password", response_model=UserOut)
def reset_password(
    body: ResetPasswordIn, response: Response, db: Session = Depends(get_db)
) -> UserOut:
    user = consume(db, body.token, AuthTokenPurpose.RESET_PASSWORD)
    if user is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {"code": "invalid_token", "message": "This link is invalid or has expired."},
        )
    change_password(db, user, body.password)
    # The link came to their inbox, so the address is confirmed too.
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(UTC)
    audit.record(db, "auth.password_reset", user_id=user.id)
    db.commit()
    set_session_cookie(response, user)
    return UserOut.of(user)


def change_password(db: Session, user: User, new_password: str) -> None:
    """Set a new password and end every existing session."""
    user.password_hash = hash_password(new_password)
    user.password_changed_at = datetime.now(UTC)
