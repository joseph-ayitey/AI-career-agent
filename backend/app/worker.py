"""Celery app. Discovery, scoring, documents and Gmail sync workers attach here
in later milestones. Only workers call outside services (see the MVP spec)."""

import logging

from celery import Celery

from app.config import get_settings

settings = get_settings()

celery_app = Celery("career_agent", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    timezone="Europe/Madrid",
)

# `celery -A app.worker` looks for `app` or `celery` in this module.
app = celery_app


@celery_app.task(name="health.ping")
def ping() -> str:
    return "pong"


@celery_app.task(name="cv.extract", max_retries=0)
def extract_cv(upload_id: str) -> None:
    """Extract an uploaded CV into unverified profile facts (F1)."""
    import uuid

    from app.db import SessionLocal
    from app.llm import get_llm_client
    from app.services.cv_extraction import mark_failed, run_extraction
    from app.storage import get_storage

    with SessionLocal() as db:
        try:
            llm, storage = get_llm_client(), get_storage()
        except Exception:
            logging.getLogger(__name__).exception("Worker could not start CV extraction")
            mark_failed(db, uuid.UUID(upload_id), "llm_not_configured")
            return
        run_extraction(db, storage, llm, uuid.UUID(upload_id))


# --- Milestones 3 to 6 --------------------------------------------------------------

celery_app.conf.beat_schedule = {
    "discover-jobs": {"task": "jobs.discover", "schedule": 6 * 60 * 60},
    "refresh-all-matches": {"task": "matches.refresh_all", "schedule": 24 * 60 * 60},
    "sync-all-gmail": {"task": "gmail.sync_all", "schedule": 30 * 60},
}

log = logging.getLogger(__name__)


def _session_and_llm():
    from app.db import SessionLocal
    from app.llm import get_llm_client

    return SessionLocal(), get_llm_client()


@celery_app.task(name="jobs.discover", max_retries=0)
def discover_jobs(force: bool = False) -> list:
    """F2: read every enabled source (each respects its own minimum interval)."""
    from app.db import SessionLocal
    from app.jobs.ingest import run_all_sources

    with SessionLocal() as db:
        return run_all_sources(db, force=force)


@celery_app.task(name="jobs.import", max_retries=0)
def import_job(import_id: str, text: str, url: str) -> None:
    import uuid

    from app.services.job_import import run_import

    db, llm = _session_and_llm()
    with db:
        run_import(db, llm, uuid.UUID(import_id), text or None, url or None)


@celery_app.task(name="matches.refresh", max_retries=0)
def refresh_matches(user_id: str) -> dict:
    import uuid

    from app.models import User
    from app.services.matching import run_matching

    db, llm = _session_and_llm()
    with db:
        user = db.get(User, uuid.UUID(user_id))
        return run_matching(db, llm, user) if user else {"status": "no_user"}


@celery_app.task(name="matches.refresh_all", max_retries=0)
def refresh_all_matches() -> int:
    """Daily: re-score candidates who have a verified profile."""
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import ProfileFact

    with SessionLocal() as db:
        user_ids = set(
            db.scalars(select(ProfileFact.user_id).where(ProfileFact.verified.is_(True)))
        )
    for uid in user_ids:
        refresh_matches.delay(str(uid))
    return len(user_ids)


@celery_app.task(name="documents.generate", max_retries=0)
def generate_documents(cv_id: str, letter_id: str) -> None:
    import uuid

    from app.services.documents import run_generation

    db, llm = _session_and_llm()
    with db:
        run_generation(db, llm, uuid.UUID(cv_id), uuid.UUID(letter_id))


@celery_app.task(name="documents.recheck", max_retries=0)
def recheck_document(doc_id: str, block_index: str = "") -> None:
    import uuid

    from app.services.documents import run_recheck

    db, llm = _session_and_llm()
    with db:
        run_recheck(db, llm, uuid.UUID(doc_id), [int(block_index)] if block_index else None)


@celery_app.task(name="screening.draft", max_retries=0)
def draft_screening(application_id: str, lang: str) -> None:
    import uuid

    from app.services.screening import run_drafting

    db, llm = _session_and_llm()
    with db:
        run_drafting(db, llm, uuid.UUID(application_id), lang)


@celery_app.task(name="gmail.connect", max_retries=0)
def gmail_connect(user_id: str, code: str) -> None:
    import uuid

    from app.models import GmailAccount
    from app.services.gmail import GmailError, connect_with_code

    db, _ = _session_and_llm()
    with db:
        try:
            connect_with_code(db, uuid.UUID(user_id), code)
        except GmailError as exc:
            log.warning("Gmail connect failed: %s", exc)
            db.rollback()
            account = db.get(GmailAccount, uuid.UUID(user_id))
            if account is not None:
                account.last_error = "connect_failed"
                db.commit()
            return
    gmail_sync.delay(user_id)


@celery_app.task(name="gmail.sync", max_retries=0)
def gmail_sync(user_id: str) -> dict:
    import uuid

    from app.services.gmail import sync_account

    db, llm = _session_and_llm()
    with db:
        return sync_account(db, llm, uuid.UUID(user_id))


@celery_app.task(name="gmail.sync_all", max_retries=0)
def gmail_sync_all() -> int:
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import GmailAccount

    with SessionLocal() as db:
        ids = list(db.scalars(select(GmailAccount.user_id).where(GmailAccount.demo.is_(False))))
    for uid in ids:
        gmail_sync.delay(str(uid))
    return len(ids)


@celery_app.task(name="gmail.revoke", max_retries=2)
def gmail_revoke(token_b64: str) -> None:
    from app.services.gmail import revoke_encrypted

    revoke_encrypted(token_b64)


# --- Milestone 7: system email and approve-and-send ------------------------------------


@celery_app.task(name="mail.verify", max_retries=0)
def mail_verify(user_id: str) -> bool:
    import uuid

    from app.db import SessionLocal
    from app.mailer import get_mailer
    from app.services.auth_email import send_verification

    with SessionLocal() as db:
        return send_verification(db, get_mailer(), uuid.UUID(user_id))


@celery_app.task(name="mail.reset", max_retries=0)
def mail_reset(user_id: str) -> bool:
    import uuid

    from app.db import SessionLocal
    from app.mailer import get_mailer
    from app.services.auth_email import send_reset

    with SessionLocal() as db:
        return send_reset(db, get_mailer(), uuid.UUID(user_id))


@celery_app.task(name="outbox.send", max_retries=0)
def outbox_send(outgoing_id: str) -> str:
    import uuid

    from app.db import SessionLocal
    from app.services.outbox import run_send
    from app.storage import get_storage

    with SessionLocal() as db:
        return run_send(db, get_storage(), uuid.UUID(outgoing_id))
