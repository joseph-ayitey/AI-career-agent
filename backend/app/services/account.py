from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app import audit
from app.models import AuditLog, Consent, CvUpload, Preferences, ProfileFact, User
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


def verified_facts(db: Session, user: User) -> list[ProfileFact]:
    """The only way later features (matching, documents) may read the profile.

    Unverified facts are never returned (spec F1: nothing extracted is used anywhere
    until the candidate verifies it).
    """
    return list(
        db.scalars(
            select(ProfileFact)
            .where(ProfileFact.user_id == user.id, ProfileFact.verified.is_(True))
            .order_by(ProfileFact.fact_type, ProfileFact.position)
        ).all()
    )


def export_user_data(db: Session, user: User, storage: Storage) -> dict:
    """Everything we hold about a user (GDPR right of access)."""
    consents = db.scalars(
        select(Consent).where(Consent.user_id == user.id).order_by(Consent.created_at)
    ).all()
    activity = db.scalars(
        select(AuditLog).where(AuditLog.user_id == user.id).order_by(AuditLog.created_at)
    ).all()
    facts = db.scalars(
        select(ProfileFact).where(ProfileFact.user_id == user.id).order_by(ProfileFact.created_at)
    ).all()
    uploads = db.scalars(select(CvUpload).where(CvUpload.user_id == user.id)).all()
    prefs = db.get(Preferences, user.id)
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
        "profile_facts": [
            {
                "id": str(f.id),
                "parent_id": str(f.parent_id) if f.parent_id else None,
                "fact_type": f.fact_type,
                "source": f.source,
                "title": f.title,
                "organisation": f.organisation,
                "description": f.description,
                "level": f.level,
                "start_date": f.start_date,
                "end_date": f.end_date,
                "is_current": f.is_current,
                "verified": f.verified,
                "created_at": f.created_at.isoformat(),
            }
            for f in facts
        ],
        "preferences": None
        if prefs is None
        else {
            "target_titles": prefs.target_titles,
            "locations": prefs.locations,
            "work_modes": prefs.work_modes,
            "contract_types": prefs.contract_types,
            "work_languages": prefs.work_languages,
            "min_salary": prefs.min_salary,
            "salary_currency": prefs.salary_currency,
        },
        "cv_uploads": [
            {
                "id": str(u.id),
                "file_type": u.file_type,
                "status": u.status,
                "created_at": u.created_at.isoformat(),
            }
            for u in uploads
        ],
        "files": storage.list(user_prefix(user.id)),
    }


def remove_cv_files(db: Session, user: User, storage: Storage) -> int:
    """Delete every stored CV file and its upload record. The caller commits."""
    removed = storage.delete_prefix(f"{user_prefix(user.id)}cv/")
    db.execute(delete(CvUpload).where(CvUpload.user_id == user.id))
    return removed


def delete_account(db: Session, user: User, storage: Storage) -> None:
    """Remove all personal data for a user.

    - Files under the user's storage prefix are deleted first, so a storage failure
      leaves the account intact and the user can retry.
    - Consents, CV uploads, profile facts and preferences cascade with the user
      (later: matches, documents, emails).
    - Audit rows are kept for cost accounting but anonymised.
    """
    user_id = user.id
    storage.delete_prefix(user_prefix(user_id))

    db.execute(update(AuditLog).where(AuditLog.user_id == user_id).values(user_id=None, details={}))
    db.delete(user)
    audit.record(db, "account.deleted")
    db.commit()
