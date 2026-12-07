"""Celery app. Discovery, scoring, documents and Gmail sync workers attach here
in later milestones. Only workers call outside services (see the MVP spec)."""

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
    from app.services.cv_extraction import run_extraction
    from app.storage import get_storage

    with SessionLocal() as db:
        run_extraction(db, get_storage(), get_llm_client(), uuid.UUID(upload_id))
