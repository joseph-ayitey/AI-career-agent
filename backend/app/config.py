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

    # Job discovery (F2)
    adzuna_app_id: str | None = None
    adzuna_app_key: str | None = None
    job_max_age_days: int = 45  # older listings are hidden as stale

    # Matching (F3)
    match_llm_top_n: int = 10  # jobs per run that get the full LLM assessment
    match_keep_top: int = 60  # jobs kept after the cheap filter, ranked by similarity
    match_essential_cap: int = 40  # highest score when an essential requirement is missing
    # Monthly LLM budget in USD for the whole app. When reached, the LLM stages pause and
    # an audit entry "budget.exceeded" is written. None = no limit. Set before the pilot.
    monthly_budget_usd: float | None = None

    # Gmail (F7). Without a Google client, only the demo inbox is available.
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str = "http://localhost:3000/api/gmail/callback"
    # Fernet key for Gmail tokens, separate from every other secret.
    # Generate one with: python scripts/new_gmail_key.py
    gmail_token_key: str | None = None
    gmail_lookback_days: int = 60
    app_base_url: str = "http://localhost:3000"
    # Local time zone for dates printed in documents (e.g. the date on a cover letter).
    app_timezone: str = "Europe/Madrid"
    # Approve-and-send: also ask Google for gmail.send. Each email still needs the
    # candidate's explicit approval of its final text. Off until Google approves the scope.
    gmail_allow_send: bool = False
    outbox_daily_limit: int = 20  # emails one user can send per day through the app

    # Outgoing system email (verification, password reset). Without SMTP_HOST, emails are
    # written to the worker log in development and refused in production.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = True
    mail_from: str = "AI Career Agent <no-reply@localhost>"
    email_verify_ttl_hours: int = 48
    password_reset_ttl_minutes: int = 60

    # Sign-in protection. Behind the web app's proxy the client address comes from
    # X-Forwarded-For; turn this off if the API is ever reachable directly.
    trust_proxy_headers: bool = True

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
