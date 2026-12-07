"""Tests run against a real Postgres (career_agent_test), never the dev database."""

import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://career:career@localhost:5432/career_agent_test",
)
os.environ.setdefault("JWT_SECRET", "test-secret-not-for-production-use-0123456789")
os.environ["LLM_PROVIDER"] = "fake"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import models  # noqa: E402,F401
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.storage import MemoryStorage, get_storage  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture(autouse=True)
def _clean_tables():
    yield
    with engine.begin() as conn:
        tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def storage():
    return MemoryStorage()


@pytest.fixture
def client(storage):
    app.dependency_overrides[get_storage] = lambda: storage
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


PASSWORD = "correct horse battery staple"


@pytest.fixture
def signed_up(client):
    resp = client.post(
        "/auth/signup",
        json={"email": "Tester@Example.org", "password": PASSWORD, "accept_terms": True},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.fixture
def consented(client, signed_up):
    resp = client.post("/account/consents", json={"consent_type": "cv_processing", "granted": True})
    assert resp.status_code == 201
    return signed_up


class ScriptedLLM:
    """Plays the LLM in tests. Set `.reply` to the JSON the model should return."""

    def __init__(self) -> None:
        self.reply = '{"roles": [], "skills": []}'
        self.prompts: list[str] = []

    def __call__(self, messages):
        self.prompts.append(messages[-1].content)
        return self.reply


@pytest.fixture
def llm_script():
    return ScriptedLLM()


@pytest.fixture
def inline_extraction(storage, llm_script):
    """Run CV extraction synchronously instead of sending it to Celery."""
    from app.llm.client import LLMClient
    from app.llm.pricing import Pricing
    from app.llm.providers import FakeProvider
    from app.routers.profile import get_extraction_queue
    from app.services.cv_extraction import run_extraction

    llm = LLMClient(FakeProvider(llm_script), Pricing())

    def run(upload_id):
        with SessionLocal() as session:
            run_extraction(session, storage, llm, upload_id)

    app.dependency_overrides[get_extraction_queue] = lambda: run
    yield llm_script
    app.dependency_overrides.pop(get_extraction_queue, None)
