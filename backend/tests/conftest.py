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
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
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


class RecordingQueue:
    """Default queue in tests: records tasks and runs nothing (no Redis, no worker)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def enqueue(self, task: str, *args: str) -> None:
        self.calls.append((task, args))


@pytest.fixture
def recorded():
    return RecordingQueue()


@pytest.fixture
def limiter():
    from app.ratelimit import MemoryLimiter

    return MemoryLimiter()


@pytest.fixture
def client(storage, recorded, limiter):
    from app.ratelimit import get_limiter
    from app.tasks import get_queue

    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_queue] = lambda: recorded
    app.dependency_overrides[get_limiter] = lambda: limiter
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


# --- Milestones 3 to 6 -----------------------------------------------------------------


class InlineQueue:
    """Runs queued worker tasks straight away, against the test database."""

    def __init__(self, llm, storage, http=None) -> None:
        from app.mailer import MemoryMailer
        from app.services.outbox import DemoSender

        self.llm, self.storage, self.http = llm, storage, http
        self.calls: list[tuple[str, tuple]] = []
        self.mailer = MemoryMailer()
        self.sender = DemoSender()

    def enqueue(self, task: str, *args: str) -> None:
        import uuid

        from app.models import User
        from app.services.documents import run_generation, run_recheck
        from app.services.gmail import sync_account
        from app.services.job_import import run_import
        from app.services.matching import run_matching
        from app.services.screening import run_drafting

        self.calls.append((task, args))
        with SessionLocal() as s:
            if task == "matches.refresh":
                run_matching(s, self.llm, s.get(User, uuid.UUID(args[0])))
            elif task == "jobs.import":
                run_import(
                    s,
                    self.llm,
                    uuid.UUID(args[0]),
                    args[1] or None,
                    args[2] or None,
                    http=self.http,
                )
            elif task == "documents.generate":
                run_generation(s, self.llm, uuid.UUID(args[0]), uuid.UUID(args[1]))
            elif task == "documents.recheck":
                run_recheck(s, self.llm, uuid.UUID(args[0]), [int(args[1])] if args[1] else None)
            elif task == "screening.draft":
                run_drafting(s, self.llm, uuid.UUID(args[0]), args[1])
            elif task == "gmail.sync":
                sync_account(s, self.llm, uuid.UUID(args[0]))
            elif task == "mail.verify":
                from app.services.auth_email import send_verification

                send_verification(s, self.mailer, uuid.UUID(args[0]))
            elif task == "mail.reset":
                from app.services.auth_email import send_reset

                send_reset(s, self.mailer, uuid.UUID(args[0]))
            elif task == "outbox.send":
                from app.services.outbox import run_send

                run_send(s, self.storage, uuid.UUID(args[0]), sender=self.sender)
            # gmail.connect and gmail.revoke call Google: recorded only.


@pytest.fixture
def demo_llm():
    from app.llm.client import LLMClient
    from app.llm.demo import DemoProvider
    from app.llm.pricing import Pricing

    return LLMClient(DemoProvider(delay_seconds=0), Pricing.from_file("app/llm/pricing.json"))


@pytest.fixture
def queue(demo_llm, storage):
    from app.tasks import get_queue

    q = InlineQueue(demo_llm, storage)
    app.dependency_overrides[get_queue] = lambda: q
    yield q
    app.dependency_overrides.pop(get_queue, None)


def add_fact(client, **fields) -> dict:
    resp = client.post("/profile/facts", json=fields)
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.fixture
def profile(client, signed_up):
    """A small verified profile (manual facts count as verified)."""
    lead = add_fact(
        client,
        fact_type="role",
        title="Warehouse Team Lead",
        organisation="Example Logistics",
        start_date="2021-03",
        is_current=True,
        description="Lead a team of six on the morning shift: picking, packing, dispatch.",
    )
    add_fact(
        client,
        fact_type="achievement",
        parent_id=lead["id"],
        title="Cut picking errors by a third by introducing a double-check at packing",
    )
    add_fact(
        client,
        fact_type="role",
        title="Café Assistant",
        organisation="Sample Café",
        start_date="2018",
        end_date="2020",
        description="Served customers, handled the till.",
    )
    for skill in ("Stock management", "Forklift driving", "Team leadership", "JavaScript", "React"):
        add_fact(client, fact_type="skill", title=skill)
    add_fact(client, fact_type="certification", title="Forklift licence")
    add_fact(client, fact_type="language", title="Spanish", level="C1")
    add_fact(client, fact_type="language", title="English", level="B2")
    add_fact(
        client,
        fact_type="education",
        title="Web development bootcamp",
        organisation="Example School",
    )
    client.put(
        "/profile/contact",
        json={"full_name": "Sam Example", "email": "sam@example.org", "city": "Barcelona"},
    )
    return client.get("/profile").json()["facts"]


@pytest.fixture
def demo_jobs(db):
    from app.jobs.ingest import DEMO_SOURCE, run_source
    from app.models import JobSource

    source_id, kind, name, config = DEMO_SOURCE
    source = JobSource(id=source_id, kind=kind, name=name, config=config, enabled=True)
    db.add(source)
    db.commit()
    return run_source(db, source, force=True)
