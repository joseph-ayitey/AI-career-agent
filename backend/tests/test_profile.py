"""F1: CV upload, extraction, review and preferences."""

import json
import uuid

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import AuditLog, CvUpload, ProfileFact, User
from app.sensitive import mentions_protected_status
from app.services.account import verified_facts
from app.services.cv_extraction import CvExtraction, facts_from_extraction
from tests.conftest import PASSWORD
from tests.cv_files import SAMPLE_LINES, make_docx, make_pdf

EXTRACTION = {
    "roles": [
        {
            "title": "Customer Support Lead",
            "organisation": "Acme Logistics",
            "start_date": "2021-03",
            "end_date": "2023-01",  # ignored: the role is current
            "is_current": True,
            "description": "Led a team of six.",
            "achievements": ["Reduced average response time by 30%."],
        },
        {
            "title": "Volunteer",
            "organisation": "Refugee welcome centre",
            "start_date": "March 2019",  # malformed date: dropped, not guessed
            "achievements": [],
        },
    ],
    "skills": ["Python", "SQL", "python", "Work permit valid until 2027"],
    "languages": [{"language": "Spanish", "level": "native"}],
    "education": [],
    "certifications": [{"name": "Residence permit (TIE)", "issuer": None}],
    "other_achievements": [],
}


def _upload(client, data: bytes, name: str = "cv.docx"):
    return client.post("/profile/cv", files={"file": (name, data, "application/octet-stream")})


def _facts(client):
    return client.get("/profile").json()["facts"]


def _by_title(facts, title):
    return next(f for f in facts if f["title"] == title)


# --- Upload checks --------------------------------------------------------------------


def test_upload_requires_cv_consent(client, signed_up, inline_extraction):
    resp = _upload(client, make_docx(SAMPLE_LINES))
    assert resp.status_code == 403


def test_upload_rejects_files_that_are_not_pdf_or_docx(client, consented, inline_extraction):
    # A text file renamed to .pdf is still refused: the type comes from the bytes.
    resp = _upload(client, b"just some text pretending to be a PDF", name="cv.pdf")
    assert resp.status_code == 415


def test_upload_rejects_large_files(client, consented, inline_extraction):
    resp = _upload(client, b"%PDF-" + b"0" * (5 * 1024 * 1024), name="cv.pdf")
    assert resp.status_code == 413


# --- Extraction -----------------------------------------------------------------------


def test_docx_extraction_creates_unverified_facts(client, consented, inline_extraction, db):
    inline_extraction.reply = json.dumps(EXTRACTION)
    resp = _upload(client, make_docx(SAMPLE_LINES))
    assert resp.status_code == 202, resp.text

    profile = client.get("/profile").json()
    assert profile["latest_upload"]["status"] == "extracted"
    facts = profile["facts"]
    assert all(not f["verified"] for f in facts)
    assert profile["verified_count"] == 0
    assert profile["pending_count"] == len(facts)

    # The CV text reached the model, wrapped as data.
    assert "Customer Support Lead" in inline_extraction.prompts[0]
    assert inline_extraction.prompts[0].startswith("<cv>")

    role = _by_title(facts, "Customer Support Lead")
    assert role["is_current"] and role["end_date"] is None
    achievement = _by_title(facts, "Reduced average response time by 30%.")
    assert achievement["parent_id"] == role["id"]
    assert _by_title(facts, "Volunteer")["start_date"] is None

    skills = [f["title"] for f in facts if f["fact_type"] == "skill"]
    assert skills == ["Python", "SQL"]  # duplicate removed, protected item dropped

    # Nothing extracted is usable until verified.
    user = db.get(User, uuid.UUID(consented["id"]))
    assert verified_facts(db, user) == []


def test_protected_status_never_stored(client, consented, inline_extraction, db):
    inline_extraction.reply = json.dumps(EXTRACTION)
    _upload(client, make_docx(SAMPLE_LINES))

    stored = " ".join(
        f"{f.title} {f.organisation} {f.description}" for f in db.scalars(select(ProfileFact))
    )
    assert "permit" not in stored.lower()
    assert "TIE" not in stored
    # Working with refugees is experience, not status: it stays.
    assert "Refugee welcome centre" in stored

    log = db.scalars(select(AuditLog).where(AuditLog.action == "cv.extracted")).one()
    assert log.details["dropped_protected"] == 2
    # The audit log never holds CV content.
    assert "Acme" not in json.dumps(log.details)


def test_pdf_extraction(client, consented, inline_extraction):
    inline_extraction.reply = json.dumps(EXTRACTION)
    resp = _upload(client, make_pdf(SAMPLE_LINES), name="cv.pdf")
    assert resp.status_code == 202
    assert client.get("/profile").json()["latest_upload"]["status"] == "extracted"
    assert "Acme Logistics" in inline_extraction.prompts[0]


def test_pdf_without_text_fails_clearly(client, consented, inline_extraction):
    _upload(client, make_pdf([]), name="scan.pdf")
    upload = client.get("/profile").json()["latest_upload"]
    assert upload["status"] == "failed"
    assert upload["error"] == "no_text_found"
    assert inline_extraction.prompts == []  # the LLM was never called


def test_invalid_model_output_fails_after_retries(client, consented, inline_extraction):
    inline_extraction.reply = "Sorry, I cannot help with that."
    _upload(client, make_docx(SAMPLE_LINES))
    upload = client.get("/profile").json()["latest_upload"]
    assert upload["status"] == "failed"
    assert upload["error"] == "llm_invalid_output"
    assert len(inline_extraction.prompts) == 3  # first try + 2 retries


def test_new_cv_replaces_pending_facts_but_keeps_verified(client, consented, inline_extraction, db):
    inline_extraction.reply = json.dumps(EXTRACTION)
    _upload(client, make_docx(SAMPLE_LINES))
    facts = _facts(client)
    python = _by_title(facts, "Python")
    achievement = _by_title(facts, "Reduced average response time by 30%.")
    client.patch(f"/profile/facts/{python['id']}", json={"verified": True})
    client.patch(f"/profile/facts/{achievement['id']}", json={"verified": True})

    inline_extraction.reply = json.dumps({"skills": ["Excel"]})
    assert _upload(client, make_docx(SAMPLE_LINES)).status_code == 202

    titles = {f["title"] for f in _facts(client)}
    assert {"Python", "Excel", "Reduced average response time by 30%."} <= titles
    assert "SQL" not in titles  # was pending, replaced
    # The unverified role stays because it holds a verified achievement.
    assert "Customer Support Lead" in titles
    # Only the newest CV file is kept.
    assert len(db.scalars(select(CvUpload)).all()) == 1


# --- Review ---------------------------------------------------------------------------


def test_verify_edit_and_delete(client, consented, inline_extraction, db):
    inline_extraction.reply = json.dumps(EXTRACTION)
    _upload(client, make_docx(SAMPLE_LINES))
    facts = _facts(client)
    role = _by_title(facts, "Customer Support Lead")

    resp = client.patch(
        f"/profile/facts/{role['id']}", json={"title": "Support Team Lead", "verified": True}
    )
    assert resp.status_code == 200
    assert resp.json()["verified"] is True
    assert resp.json()["title"] == "Support Team Lead"

    user = db.get(User, uuid.UUID(consented["id"]))
    assert [f.title for f in verified_facts(db, user)] == ["Support Team Lead"]

    # Deleting a role removes its achievements too.
    assert client.delete(f"/profile/facts/{role['id']}").status_code == 204
    titles = {f["title"] for f in _facts(client)}
    assert "Support Team Lead" not in titles
    assert "Reduced average response time by 30%." not in titles


def test_edit_cannot_add_protected_status(client, consented, inline_extraction):
    inline_extraction.reply = json.dumps(EXTRACTION)
    _upload(client, make_docx(SAMPLE_LINES))
    role = _by_title(_facts(client), "Customer Support Lead")
    resp = client.patch(
        f"/profile/facts/{role['id']}", json={"description": "Hold a valid work permit."}
    )
    assert resp.status_code == 422


def test_manual_fact_is_verified(client, signed_up):
    resp = client.post(
        "/profile/facts",
        json={"fact_type": "certification", "title": "First Aid", "start_date": "2024"},
    )
    assert resp.status_code == 201
    assert resp.json()["verified"] is True
    assert resp.json()["source"] == "manual"


def test_manual_fact_rules(client, signed_up):
    bad_status = client.post(
        "/profile/facts", json={"fact_type": "skill", "title": "Spanish nationality"}
    )
    assert bad_status.status_code == 422

    bad_date = client.post(
        "/profile/facts", json={"fact_type": "role", "title": "Cook", "start_date": "2020-13"}
    )
    assert bad_date.status_code == 422

    skill = client.post("/profile/facts", json={"fact_type": "skill", "title": "SQL"}).json()
    under_skill = client.post(
        "/profile/facts",
        json={"fact_type": "achievement", "title": "Won a prize", "parent_id": skill["id"]},
    )
    assert under_skill.status_code == 422


def test_facts_are_private_to_their_owner(client, signed_up):
    fact = client.post("/profile/facts", json={"fact_type": "skill", "title": "SQL"}).json()
    client.post("/auth/logout")
    client.post(
        "/auth/signup",
        json={"email": "other@example.org", "password": PASSWORD, "accept_terms": True},
    )
    assert client.patch(f"/profile/facts/{fact['id']}", json={"verified": False}).status_code == 404
    assert client.delete(f"/profile/facts/{fact['id']}").status_code == 404
    assert client.get("/profile").json()["facts"] == []


# --- Preferences ----------------------------------------------------------------------


def test_preferences_round_trip(client, signed_up):
    assert client.get("/profile/preferences").json()["target_titles"] == []

    body = {
        "target_titles": ["Data Analyst", "Data Analyst", "BI Analyst"],
        "locations": ["Barcelona"],
        "work_modes": ["remote", "hybrid"],
        "contract_types": ["permanent"],
        "work_languages": ["English", "Spanish"],
        "min_salary": 28000,
        "salary_currency": "EUR",
    }
    resp = client.put("/profile/preferences", json=body)
    assert resp.status_code == 200
    assert resp.json()["target_titles"] == ["Data Analyst", "BI Analyst"]
    assert client.get("/profile/preferences").json()["min_salary"] == 28000


def test_preferences_validation(client, signed_up):
    resp = client.put("/profile/preferences", json={"work_modes": ["on the moon"]})
    assert resp.status_code == 422


# --- Account integration --------------------------------------------------------------


def test_export_and_delete_include_profile(client, consented, inline_extraction, storage, db):
    inline_extraction.reply = json.dumps(EXTRACTION)
    _upload(client, make_docx(SAMPLE_LINES))
    client.put("/profile/preferences", json={"locations": ["Barcelona"]})

    data = client.get("/account/export").json()
    assert any(f["title"] == "Python" for f in data["profile_facts"])
    assert data["preferences"]["locations"] == ["Barcelona"]
    assert len(data["cv_uploads"]) == 1
    assert len(data["files"]) == 1

    assert client.post("/account/delete", json={"password": PASSWORD}).status_code == 204
    assert db.scalars(select(ProfileFact)).all() == []
    assert db.scalars(select(CvUpload)).all() == []
    assert storage.objects == {}


# --- Units ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Valid work permit",
        "Authorised to work in the EU",
        "Residence permit holder",
        "Asylum seeker",
        "Permiso de trabajo vigente",
        "Solicitante de protección internacional",
        "Nacionalidad: española",
        "NIE: X1234567L",
        "Permís de treball",
    ],
)
def test_protected_status_detected(text):
    assert mentions_protected_status(text)


@pytest.mark.parametrize(
    "text",
    [
        "Volunteer at a refugee welcome centre",
        "Visa Inc. payments analyst",
        "Wore a tie to every client meeting",
        "Work planning and scheduling",
    ],
)
def test_ordinary_text_not_flagged(text):
    assert not mentions_protected_status(text)


def test_achievement_dropped_with_its_protected_role():
    data = CvExtraction.model_validate(
        {"roles": [{"title": "Work permit sponsor liaison", "achievements": ["Did a thing"]}]}
    )
    facts, dropped = facts_from_extraction(data, user_id=uuid.uuid4(), cv_upload_id=uuid.uuid4())
    assert facts == []
    assert dropped == 2


# --- Failure handling -----------------------------------------------------------------


def test_missing_api_key_fails_clearly(client, consented, storage, monkeypatch):
    from app.llm.client import LLMClient
    from app.llm.pricing import Pricing
    from app.llm.providers import AnthropicProvider
    from app.main import app
    from app.routers.profile import get_extraction_queue
    from app.services.cv_extraction import run_extraction

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    llm = LLMClient(AnthropicProvider(), Pricing())

    def run(upload_id):
        with SessionLocal() as session:
            run_extraction(session, storage, llm, upload_id)

    app.dependency_overrides[get_extraction_queue] = lambda: run
    try:
        _upload(client, make_docx(SAMPLE_LINES))
    finally:
        app.dependency_overrides.pop(get_extraction_queue, None)
    upload = client.get("/profile").json()["latest_upload"]
    assert upload["status"] == "failed"
    assert upload["error"] == "llm_not_configured"


def test_stuck_upload_does_not_block_forever(client, consented, db):
    from datetime import UTC, datetime, timedelta

    from app.main import app
    from app.routers.profile import get_extraction_queue

    app.dependency_overrides[get_extraction_queue] = lambda: lambda upload_id: None  # lost task
    try:
        assert _upload(client, make_docx(SAMPLE_LINES)).status_code == 202
        assert _upload(client, make_docx(SAMPLE_LINES)).status_code == 409  # still "reading"

        stuck = db.scalars(select(CvUpload)).one()
        stuck.created_at = datetime.now(UTC) - timedelta(minutes=20)
        db.commit()
        assert _upload(client, make_docx(SAMPLE_LINES)).status_code == 202
    finally:
        app.dependency_overrides.pop(get_extraction_queue, None)


def test_withdrawing_cv_consent_deletes_cv_files_but_keeps_facts(
    client, consented, inline_extraction, storage, db
):
    inline_extraction.reply = json.dumps(EXTRACTION)
    _upload(client, make_docx(SAMPLE_LINES))
    assert storage.list("users/") != []

    resp = client.post(
        "/account/consents", json={"consent_type": "cv_processing", "granted": False}
    )
    assert resp.status_code == 201
    assert storage.list("users/") == []
    assert db.scalars(select(CvUpload)).all() == []
    assert _facts(client) != []  # the candidate's profile is theirs to keep or delete
    # And no new upload without consent.
    assert _upload(client, make_docx(SAMPLE_LINES)).status_code == 403


def test_language_can_be_changed(client, signed_up):
    resp = client.put("/account/language", json={"language": "es"})
    assert resp.status_code == 200
    assert client.get("/auth/me").json()["language"] == "es"
    assert client.put("/account/language", json={"language": "fr"}).status_code == 422
