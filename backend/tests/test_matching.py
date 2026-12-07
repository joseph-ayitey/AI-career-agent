"""F3: two-stage scoring, reasons, caps, feedback, cost and budget."""

import json
from decimal import Decimal

from sqlalchemy import select

from app.config import get_settings
from app.llm.client import LLMClient
from app.llm.pricing import Pricing
from app.llm.providers import FakeProvider
from app.models import AuditLog, Job, Match, User
from app.services.matching import MatchAssessment, apply_rules, run_matching
from tests.conftest import add_fact


def _prefs(client, **kw):
    body = {
        "target_titles": ["Warehouse supervisor"],
        "locations": ["Barcelona"],
        "work_modes": ["onsite", "hybrid"],
        "contract_types": [],
        "work_languages": ["Spanish", "English"],
    }
    body.update(kw)
    assert client.put("/profile/preferences", json=body).status_code == 200


def test_no_verified_facts_means_no_matching(client, signed_up, demo_jobs, queue):
    client.post("/jobs/matches/refresh")
    assert client.get("/jobs/matches").json()["last_run"]["status"] == "no_verified_facts"


def test_cheap_filter_then_llm_assessment(client, profile, demo_jobs, queue):
    _prefs(client)
    assert client.post("/jobs/matches/refresh").status_code == 202
    data = client.get("/jobs/matches").json()
    run = data["last_run"]
    assert run["status"] == "done"
    assert run["dropped_by_filter"] > 0  # Madrid and remote-only jobs fail the hard filter
    titles = [m["job"]["title"] for m in data["matches"]]
    assert "Operations Coordinator" not in titles  # Madrid
    assert "Junior Frontend Developer (React)" in titles
    assert 0 < run["assessed"] <= get_settings().match_llm_top_n
    for m in data["matches"]:
        assert m["summary"] and m["requirements"]  # every score explains itself


def test_missing_essential_caps_the_score_and_comes_first(client, profile, demo_jobs, queue):
    _prefs(client, target_titles=["Data analyst"])
    client.post("/jobs/matches/refresh")
    m = next(
        m
        for m in client.get("/jobs/matches").json()["matches"]
        if m["job"]["title"] == "Data Analyst"
    )
    assert m["essential_missing"] is True
    assert m["score"] <= get_settings().match_essential_cap
    first = m["requirements"][0]
    assert first["essential"] and first["status"] == "missing"


def test_rules_enforced_in_code():
    assessment = MatchAssessment(
        score=95,
        summary="Great",
        requirements=[
            {"requirement": "Python", "essential": False, "status": "met", "fact_ids": ["made-up"]},
            {"requirement": "Degree", "essential": True, "status": "missing"},
            {"requirement": "Excel", "essential": False, "status": "met", "fact_ids": ["f1"]},
        ],
    )
    result = apply_rules(assessment, {"f1"})
    assert result["score"] == get_settings().match_essential_cap
    by_req = {r["requirement"]: r for r in result["requirements"]}
    assert by_req["Python"]["status"] == "partial"  # "met" without a real fact is not proven
    assert by_req["Python"]["fact_ids"] == []
    assert result["requirements"][0]["requirement"] == "Degree"


def test_scorer_sees_only_verified_facts_and_no_salary(client, profile, demo_jobs, db):
    # An unverified fact (as if from a CV) must never reach the prompt.
    from app.models import FactSource, ProfileFact

    user = db.scalar(select(User))
    db.add(
        ProfileFact(
            user_id=user.id,
            fact_type="skill",
            source=FactSource.CV.value,
            title="Unverified Secret Skill",
            verified=False,
        )
    )
    db.commit()
    _prefs(client, min_salary=31415)
    prompts = []

    def responder(messages):
        prompts.append(messages[-1].content)
        return json.dumps({"score": 70, "summary": "ok", "requirements": [], "deal_breakers": []})

    llm = LLMClient(FakeProvider(responder), Pricing())
    run_matching(db, llm, db.get(User, user.id))
    assert prompts
    assert all("Unverified Secret Skill" not in p for p in prompts)
    assert all("31415" not in p for p in prompts)
    assert any("Warehouse Team Lead" in p for p in prompts)


def test_feedback_is_stored(client, profile, demo_jobs, queue, db):
    _prefs(client)
    client.post("/jobs/matches/refresh")
    m = client.get("/jobs/matches").json()["matches"][0]
    resp = client.post(
        f"/jobs/matches/{m['id']}/feedback", json={"feedback": "wrong", "note": "Too senior"}
    )
    assert resp.status_code == 200
    row = db.get(Match, m["id"])
    assert (row.feedback, row.feedback_note) == ("wrong", "Too senior")
    assert db.scalar(select(AuditLog).where(AuditLog.action == "match.feedback"))


def test_profile_change_marks_matches_for_rescoring(client, profile, demo_jobs, queue):
    _prefs(client)
    client.post("/jobs/matches/refresh")
    assert not any(m["outdated"] for m in client.get("/jobs/matches").json()["matches"])
    add_fact(client, fact_type="skill", title="Excel")
    assert all(m["outdated"] for m in client.get("/jobs/matches").json()["matches"])


def test_refresh_is_rate_limited(client, profile, queue):
    assert client.post("/jobs/matches/refresh").status_code == 202
    assert client.post("/jobs/matches/refresh").status_code == 429


def test_cost_is_logged_per_run(client, profile, demo_jobs, queue, db):
    _prefs(client)
    client.post("/jobs/matches/refresh")
    run = db.scalar(select(AuditLog).where(AuditLog.action == "match.run"))
    assert run.user_id is not None and "cost_usd" in run.details


def test_budget_reached_pauses_llm_stage(client, profile, demo_jobs, queue, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "monthly_budget_usd", 1.0)
    db.add(AuditLog(action="llm.call", cost_usd=Decimal("2.5")))
    db.commit()
    _prefs(client)
    client.post("/jobs/matches/refresh")
    data = client.get("/jobs/matches").json()
    assert data["last_run"]["status"] == "budget_exceeded"
    assert data["last_run"]["assessed"] == 0
    assert db.scalar(select(AuditLog).where(AuditLog.action == "budget.exceeded"))


def test_dismissed_matches_are_hidden(client, profile, demo_jobs, queue):
    _prefs(client)
    client.post("/jobs/matches/refresh")
    m = client.get("/jobs/matches").json()["matches"][0]
    client.post(f"/jobs/matches/{m['id']}/dismiss")
    ids = [x["id"] for x in client.get("/jobs/matches").json()["matches"]]
    assert m["id"] not in ids
    assert m["id"] in [
        x["id"] for x in client.get("/jobs/matches?show_dismissed=true").json()["matches"]
    ]


def test_job_detail_has_description(client, profile, demo_jobs, db):
    job = db.scalar(select(Job).where(Job.title == "Data Analyst"))
    detail = client.get(f"/jobs/{job.id}").json()
    assert "Requirements" in detail["description"]
