from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User
from app.security import decode_session_token, password_version


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(get_settings().session_cookie_name)
    decoded = decode_session_token(token) if token else None
    user = db.get(User, decoded[0]) if decoded else None
    # Sessions from before the last password change are no longer valid.
    if user is not None and decoded[1] != password_version(user.password_changed_at):
        user = None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    return user
