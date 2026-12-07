from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"

    database_url: str = "postgresql+psycopg://career:career@localhost:5432/career_agent"
    redis_url: str = "redis://localhost:6379/0"

    # Auth
    jwt_secret: str
    jwt_ttl_minutes: int = 60 * 24
    session_cookie_name: str = "session"
    cookie_secure: bool = False

    # Storage (S3-compatible; SeaweedFS locally)
    s3_endpoint_url: str | None = None
    s3_bucket: str = "career-agent"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str = "eu-west-1"
    # Encryption at rest for every object. On in production; the local SeaweedFS stand-in
    # does not support it, so docker-compose sets this to "" (off) for development only.
    s3_server_side_encryption: str = "AES256"

    # LLM
    llm_provider: str = "fake"  # "fake" (tests), "demo" (no key, example CV) or "anthropic"
    llm_pricing_file: str | None = None
    llm_effort: str = "medium"  # low | medium | high | xhigh | max

    # One model per task, so each can be tuned or swapped on its own (env: LLM_MODEL_<TASK>).
    # All start on Claude Opus 5.5; change one only after measuring quality on that task.
    llm_model_cv_extraction: str = "claude-opus-5-5"  # F1: CV -> profile facts
    llm_model_job_parsing: str = "claude-opus-5-5"  # F2: pasted job text -> listing
    llm_model_match_scoring: str = "claude-opus-5-5"  # F3: score, reasons, gaps
    llm_model_document_writing: str = "claude-opus-5-5"  # F4: tailored CV and cover letter
    llm_model_claim_check: str = "claude-opus-5-5"  # F4: link each claim to a fact
    llm_model_screening_answers: str = "claude-opus-5-5"  # F5: draft answers
    llm_model_email_classification: str = "claude-opus-5-5"  # F7: sort recruitment emails
    llm_model_email_reply: str = "claude-opus-5-5"  # F7: reply drafts

    # CV upload limits
    cv_max_bytes: int = 5 * 1024 * 1024
    cv_max_chars: int = 60_000  # longer text is refused, never silently cut

    # Version of the terms and privacy notice the user accepts at signup.
    terms_version: str = "draft-2026-12"


@lru_cache
def get_settings() -> Settings:
    return Settings()
