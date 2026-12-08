"""Email verification and password reset links.

Tokens are random, single use and short lived. Only their SHA-256 hash is stored, so a
database leak does not hand out working links. The emails themselves are sent by the
worker (tasks mail.verify and mail.reset).
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.mailer import Mail, Mailer
from app.models import AuthToken, AuthTokenPurpose, User


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def issue(db: Session, user: User, purpose: AuthTokenPurpose) -> str:
    s = get_settings()
    ttl = (
        timedelta(hours=s.email_verify_ttl_hours)
        if purpose == AuthTokenPurpose.VERIFY_EMAIL
        else timedelta(minutes=s.password_reset_ttl_minutes)
    )
    # Only the newest link of each kind works.
    db.execute(
        update(AuthToken)
        .where(
            AuthToken.user_id == user.id,
            AuthToken.purpose == purpose.value,
            AuthToken.used_at.is_(None),
        )
        .values(used_at=datetime.now(UTC))
    )
    raw = secrets.token_urlsafe(32)
    db.add(
        AuthToken(
            user_id=user.id,
            purpose=purpose.value,
            token_hash=_hash(raw),
            expires_at=datetime.now(UTC) + ttl,
        )
    )
    db.commit()
    return raw


def consume(db: Session, raw: str, purpose: AuthTokenPurpose) -> User | None:
    """The token's user, marking the token used; None if unknown, used or expired."""
    row = db.scalar(
        select(AuthToken).where(
            AuthToken.token_hash == _hash(raw or ""), AuthToken.purpose == purpose.value
        )
    )
    if row is None or row.used_at is not None or row.expires_at < datetime.now(UTC):
        return None
    row.used_at = datetime.now(UTC)
    return db.get(User, row.user_id)


TEXTS = {
    "en": {
        "verify_subject": "Confirm your email for AI Career Agent",
        "verify_body": "Hello,\n\nPlease confirm your email address by opening this link:\n\n"
        "{link}\n\nThe link works for {hours} hours. If you didn't create an account, you "
        "can ignore this email.",
        "reset_subject": "Reset your AI Career Agent password",
        "reset_body": "Hello,\n\nSomeone asked to reset the password for this email address. "
        "To choose a new password, open this link:\n\n{link}\n\nThe link works for {minutes} "
        "minutes and only once. If it wasn't you, ignore this email: your password stays "
        "the same.",
    },
    "es": {
        "verify_subject": "Confirma tu correo en AI Career Agent",
        "verify_body": "Hola:\n\nConfirma tu dirección de correo abriendo este enlace:\n\n"
        "{link}\n\nEl enlace funciona durante {hours} horas. Si no has creado una cuenta, "
        "puedes ignorar este correo.",
        "reset_subject": "Restablece tu contraseña de AI Career Agent",
        "reset_body": "Hola:\n\nAlguien ha pedido restablecer la contraseña de esta dirección. "
        "Para elegir una contraseña nueva, abre este enlace:\n\n{link}\n\nEl enlace funciona "
        "durante {minutes} minutos y una sola vez. Si no has sido tú, ignora este correo: tu "
        "contraseña no cambia.",
    },
    "ca": {
        "verify_subject": "Confirma el teu correu a AI Career Agent",
        "verify_body": "Hola,\n\nConfirma la teva adreça de correu obrint aquest enllaç:\n\n"
        "{link}\n\nL'enllaç funciona durant {hours} hores. Si no has creat cap compte, pots "
        "ignorar aquest correu.",
        "reset_subject": "Restableix la contrasenya d'AI Career Agent",
        "reset_body": "Hola,\n\nAlgú ha demanat restablir la contrasenya d'aquesta adreça. "
        "Per triar-ne una de nova, obre aquest enllaç:\n\n{link}\n\nL'enllaç funciona durant "
        "{minutes} minuts i només una vegada. Si no has estat tu, ignora aquest correu: la "
        "contrasenya no canvia.",
    },
}


def send_verification(db: Session, mailer: Mailer, user_id: uuid.UUID) -> bool:
    user = db.get(User, user_id)
    if user is None or user.email_verified_at is not None:
        return False
    s = get_settings()
    t = TEXTS.get(user.language, TEXTS["en"])
    raw = issue(db, user, AuthTokenPurpose.VERIFY_EMAIL)
    link = f"{s.app_base_url}/verify-email?token={raw}"
    mailer.send(
        Mail(
            user.email,
            t["verify_subject"],
            t["verify_body"].format(link=link, hours=s.email_verify_ttl_hours),
        )
    )
    audit.record(db, "auth.verification_sent", user_id=user.id)
    db.commit()
    return True


def send_reset(db: Session, mailer: Mailer, user_id: uuid.UUID) -> bool:
    user = db.get(User, user_id)
    if user is None:
        return False
    s = get_settings()
    t = TEXTS.get(user.language, TEXTS["en"])
    raw = issue(db, user, AuthTokenPurpose.RESET_PASSWORD)
    link = f"{s.app_base_url}/reset-password?token={raw}"
    mailer.send(
        Mail(
            user.email,
            t["reset_subject"],
            t["reset_body"].format(link=link, minutes=s.password_reset_ttl_minutes),
        )
    )
    audit.record(db, "auth.reset_sent", user_id=user.id)
    db.commit()
    return True
