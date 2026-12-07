from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.models import AuditLog, Consent, User
from app.storage import Storage, user_prefix


def latest_consents(db: Session, user: User) -> dict[str, Consent]:
    """The most recent consent row per type (older rows are kept as history)."""
    rows = db.scalars(
        select(Consent).where(Consent.user_id == user.id).order_by(Consent.created_at, Consent.id)
    ).all()
    latest: dict[str, Consent] = {}
    for row in rows:
        latest[row.consent_type] = row
    return latest


def has_consent(db: Session, user: User, consent_type: str) -> bool:
    row = latest_consents(db, user).get(consent_type)
    return bool(row and row.granted)


def export_user_data(db: Session, user: User, storage: Storage) -> dict:
    """Everything we hold about a user (GDPR right of access)."""
    consents = db.scalars(
        select(Consent).where(Consent.user_id == user.id).order_by(Consent.created_at)
    ).all()
    activity = db.scalars(
        select(AuditLog).where(AuditLog.user_id == user.id).order_by(AuditLog.created_at)
    ).all()
    return {
        "user": {
            "id": str(user.id),
            "email": user.email,
            "language": user.language,
            "created_at": user.created_at.isoformat(),
        },
        "consents": [
            {
                "consent_type": c.consent_type,
                "granted": c.granted,
                "policy_version": c.policy_version,
                "created_at": c.created_at.isoformat(),
            }
            for c in consents
        ],
        "activity": [
            {"action": a.action, "details": a.details, "created_at": a.created_at.isoformat()}
            for a in activity
        ],
        "files": storage.list(user_prefix(user.id)),
    }


def delete_account(db: Session, user: User, storage: Storage) -> None:
    """Remove all personal data for a user.

    - Files under the user's storage prefix are deleted first, so a storage failure
      leaves the account intact and the user can retry.
    - Consents (and later: profile facts, matches, documents, emails) cascade with the user.
    - Audit rows are kept for cost accounting but anonymised.
    """
    user_id = user.id
    storage.delete_prefix(user_prefix(user_id))

    db.execute(update(AuditLog).where(AuditLog.user_id == user_id).values(user_id=None, details={}))
    db.delete(user)
    audit.record(db, "account.deleted")
    db.commit()
