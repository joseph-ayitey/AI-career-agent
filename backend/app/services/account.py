from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app import audit
from app.models import (
    Application,
    AuditLog,
    Consent,
    ContactDetails,
    CvUpload,
    Document,
    Email,
    GmailAccount,
    Job,
    Match,
    Preferences,
    ProfileFact,
    ScreeningAnswer,
    User,
)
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
        **export_job_search_data(db, user),
    }


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def export_job_search_data(db: Session, user: User) -> dict:
    """Milestones 3 to 6: contact details, matches, applications, documents, emails."""
    contact = db.get(ContactDetails, user.id)
    matches = db.execute(
        select(Match, Job).join(Job, Job.id == Match.job_id).where(Match.user_id == user.id)
    ).all()
    apps = db.execute(
        select(Application, Job)
        .join(Job, Job.id == Application.job_id)
        .where(Application.user_id == user.id)
    ).all()
    docs = db.scalars(select(Document).where(Document.user_id == user.id)).all()
    app_ids = [a.id for a, _ in apps]
    answers = (
        db.scalars(select(ScreeningAnswer).where(ScreeningAnswer.application_id.in_(app_ids))).all()
        if app_ids
        else []
    )
    gmail = db.get(GmailAccount, user.id)
    emails = db.scalars(select(Email).where(Email.user_id == user.id)).all()
    from app.models import OutgoingEmail

    outgoing = db.scalars(select(OutgoingEmail).where(OutgoingEmail.user_id == user.id)).all()
    return {
        "outgoing_emails": [
            {
                "kind": o.kind,
                "application_id": str(o.application_id) if o.application_id else None,
                "to": o.to_address,
                "subject": o.subject,
                "body": o.body,
                "status": o.status,
                "approved_at": _iso(o.approved_at),
                "sent_at": _iso(o.sent_at),
            }
            for o in outgoing
        ],
        "contact_details": None
        if contact is None
        else {
            "full_name": contact.full_name,
            "email": contact.email,
            "phone": contact.phone,
            "city": contact.city,
            "links": contact.links,
        },
        "matches": [
            {
                "job": f"{j.title} · {j.company}",
                "score": m.score,
                "summary": m.summary,
                "requirements": m.requirements,
                "feedback": m.feedback,
                "feedback_note": m.feedback_note,
            }
            for m, j in matches
        ],
        "applications": [
            {
                "id": str(a.id),
                "job": f"{j.title} · {j.company}",
                "status": a.status,
                "notes": a.notes,
                "applied_at": _iso(a.applied_at),
                "history": [
                    {
                        "from": e.from_status,
                        "to": e.to_status,
                        "source": e.source,
                        "at": _iso(e.created_at),
                    }
                    for e in a.events
                ],
            }
            for a, j in apps
        ],
        "documents": [
            {
                "id": str(d.id),
                "application_id": str(d.application_id),
                "kind": d.kind,
                "version": d.version,
                "status": d.status,
                "text": [b["text"] for b in d.blocks],
                "claims": [
                    {"text": c.text, "fact_ids": c.fact_ids, "status": c.status} for c in d.claims
                ],
            }
            for d in docs
        ],
        "screening_answers": [
            {"application_id": str(q.application_id), "question": q.question, "answer": q.answer}
            for q in answers
        ],
        "gmail": None
        if gmail is None
        else {
            "google_email": gmail.google_email,
            "demo": gmail.demo,
            "connected_at": _iso(gmail.connected_at),
        },
        "emails": [
            {
                "sender": e.sender,
                "subject": e.subject,
                "snippet": e.snippet,
                "category": e.user_category or e.category,
                "draft_reply": e.draft_reply,
                "received_at": _iso(e.received_at),
            }
            for e in emails
        ],
    }


def remove_cv_files(db: Session, user: User, storage: Storage) -> int:
    """Delete every stored CV file and its upload record. The caller commits."""
    removed = storage.delete_prefix(f"{user_prefix(user.id)}cv/")
    db.execute(delete(CvUpload).where(CvUpload.user_id == user.id))
    return removed


def delete_account(db: Session, user: User, storage: Storage) -> bytes | None:
    """Remove all personal data for a user.

    - Files under the user's storage prefix are deleted first, so a storage failure
      leaves the account intact and the user can retry.
    - Every other table (facts, preferences, matches, applications, documents, claims,
      emails, Gmail connection, pasted jobs) cascades with the user in the database.
    - Audit rows are kept for cost accounting but anonymised.

    Returns the encrypted Gmail token, if any, so the caller can have it revoked.
    """
    user_id = user.id
    storage.delete_prefix(user_prefix(user_id))
    gmail = db.get(GmailAccount, user_id)
    token = gmail.token_encrypted if gmail is not None and not gmail.demo else None

    db.execute(update(AuditLog).where(AuditLog.user_id == user_id).values(user_id=None, details={}))
    db.delete(user)
    audit.record(db, "account.deleted")
    db.commit()
    return token
