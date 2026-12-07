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

    # Storage (S3-compatible; MinIO locally)
    s3_endpoint_url: str | None = None
    s3_bucket: str = "career-agent"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str = "eu-west-1"

    # LLM
    llm_provider: str = "fake"  # "fake" or "anthropic"
    llm_pricing_file: str | None = None
    llm_effort: str = "medium"  # low | medium | high | xhigh | max
    llm_model_cv_extraction: str = "claude-opus-5-5"

    # CV upload limits
    cv_max_bytes: int = 5 * 1024 * 1024
    cv_max_chars: int = 60_000  # longer text is refused, never silently cut

    # Version of the terms and privacy notice the user accepts at signup.
    terms_version: str = "draft-2026-12"


@lru_cache
def get_settings() -> Settings:
    return Settings()
