"""Demo mode (LLM_PROVIDER=demo): the whole CV flow works with no API key."""

import pytest

from app.config import get_settings
from app.db import SessionLocal
from app.llm.client import LLMClient
from app.llm.demo import DEMO_CV_EXTRACTION, DemoProvider
from app.llm.pricing import Pricing
from app.llm.providers import LLMNotConfiguredError, Message, build_provider
from app.main import app
from app.routers.profile import get_extraction_queue
from app.sensitive import mentions_protected_status
from app.services.cv_extraction import CvExtraction, run_extraction
from tests.cv_files import SAMPLE_LINES, make_docx


@pytest.fixture
def demo_extraction(storage, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_provider", "demo")
    llm = LLMClient(DemoProvider(delay_seconds=0), Pricing.from_file("app/llm/pricing.json"))

    def run(upload_id):
        with SessionLocal() as session:
            run_extraction(session, storage, llm, upload_id)

    app.dependency_overrides[get_extraction_queue] = lambda: run
    yield
    app.dependency_overrides.pop(get_extraction_queue, None)


def test_build_provider_knows_demo():
    assert isinstance(build_provider("demo"), DemoProvider)


def test_demo_data_is_valid_and_free_of_protected_status():
    data = CvExtraction.model_validate(DEMO_CV_EXTRACTION)
    texts = [r.title for r in data.roles] + [r.description or "" for r in data.roles]
    texts += [a for r in data.roles for a in r.achievements] + data.skills
    assert not mentions_protected_status(*texts)


def test_demo_upload_gives_example_profile_for_review(client, consented, demo_extraction):
    upload = ("cv.docx", make_docx(SAMPLE_LINES), "application/octet-stream")
    resp = client.post("/profile/cv", files={"file": upload})
    assert resp.status_code == 202, resp.text

    profile = client.get("/profile").json()
    assert profile["demo_mode"] is True
    assert profile["latest_upload"]["status"] == "extracted"
    assert profile["verified_count"] == 0
    titles = {f["title"] for f in profile["facts"]}
    assert "Warehouse Team Lead" in titles
    assert "Forklift driving" in titles
    # Every organisation is labelled, so demo facts stay recognisable later.
    orgs = {f["organisation"] for f in profile["facts"] if f["organisation"]}
    assert orgs and all("(demo)" in o for o in orgs)


def test_profile_reports_demo_mode_off_by_default(client, signed_up):
    assert client.get("/profile").json()["demo_mode"] is False


def test_demo_mode_does_not_pretend_to_do_other_tasks():
    with pytest.raises(LLMNotConfiguredError):
        DemoProvider(delay_seconds=0).complete(
            model="x", system="s", messages=[Message("user", "a job advert")], max_tokens=10
        )
