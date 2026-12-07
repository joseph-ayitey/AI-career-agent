"""F5 application pack (screening answers) and F6 tracker."""

import json

import pytest
from sqlalchemy import select

from app.llm.client import LLMClient
from app.llm.pricing import Pricing
from app.models import ApplicationEvent, Job
from app.sensitive import sensitive_question_category
from tests.test_documents import ByPrompt


def _job(db, title="Warehouse Shift Supervisor"):
    return db.scalar(select(Job).where(Job.title == title))


def _save(client, job):
    return client.post("/applications", json={"job_id": str(job.id)}).json()["id"]


# --- Sensitive questions ------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "category"),
    [
        ("Are you legally authorised to work in Spain?", "work_authorisation"),
        ("Do you require visa sponsorship?", "work_authorisation"),
        ("¿Tienes permiso de trabajo?", "work_authorisation"),
        ("Tens permís de treball?", "work_authorisation"),
        ("What are your salary expectations?", "salary"),
        ("¿Cuáles son tus pretensiones salariales?", "salary"),
        ("Have you ever been convicted of a criminal offence?", "legal_declaration"),
        ("¿Tienes antecedentes penales?", "legal_declaration"),
        ("Do you have a disability we should know about?", "health"),
        ("What is your gender?", "diversity"),
        ("¿Cuál es tu fecha de nacimiento?", "diversity"),
        ("Why are you interested in this role?", None),
        ("Describe your most relevant experience.", None),
        ("¿Por qué te interesa este puesto?", None),
    ],
)
def test_sensitive_question_detection(question, category):
    assert sensitive_question_category(question) == category


def test_common_questions_drafted_but_sensitive_never_sent(client, profile, demo_jobs, queue, db):
    provider_prompts: list[str] = []

    from app.llm.demo_tasks import RESPONDERS

    def spy(prompt_id):
        def run(text):
            provider_prompts.append(text)
            return RESPONDERS[prompt_id](text)

        return run

    queue.llm = LLMClient(
        ByPrompt({"screening.answer": spy("screening.answer"), "claim.check": spy("claim.check")}),
        Pricing(),
    )
    app_id = _save(client, _job(db))
    assert client.post(f"/applications/{app_id}/questions/draft").status_code == 202
    questions = client.get(f"/applications/{app_id}").json()["questions"]
    sensitive = [q for q in questions if q["sensitive_category"]]
    assert {q["sensitive_category"] for q in sensitive} == {"work_authorisation", "salary"}
    assert all(q["answer"] is None and q["state"] == "sensitive" for q in sensitive)
    # Not one sensitive question reached the model.
    for q in sensitive:
        assert all(q["question"] not in p for p in provider_prompts)
    drafted = [q for q in questions if q["state"] == "drafted"]
    assert drafted and all(q["answer"] and q["fact_ids"] for q in drafted)


def test_answers_that_fail_the_claim_check_are_dropped(client, profile, demo_jobs, queue, db):
    def writer(_):
        return {
            "answers": [
                {"n": 0, "can_answer": True, "answer": "I led 200 people at NASA.", "fact_ids": []}
            ]
        }

    def checker(prompt):
        return {"verdicts": [{"n": 0, "fact_ids": [], "supported": False}]}

    queue.llm = LLMClient(ByPrompt({"screening.answer": writer, "claim.check": checker}), Pricing())
    app_id = _save(client, _job(db))
    resp = client.post(
        f"/applications/{app_id}/questions", json={"questions": ["Tell us about leadership."]}
    )
    assert resp.status_code == 201
    q = client.get(f"/applications/{app_id}").json()["questions"][0]
    assert q["state"] == "no_facts" and q["answer"] is None


def test_candidate_can_edit_answers_but_not_store_sensitive_ones(
    client, profile, demo_jobs, queue, db
):
    app_id = _save(client, _job(db))
    added = client.post(
        f"/applications/{app_id}/questions",
        json={"questions": ["What is your notice period?", "What are your salary expectations?"]},
    ).json()
    normal, sensitive = added
    assert sensitive["state"] == "sensitive"
    edited = client.patch(f"/questions/{normal['id']}", json={"answer": "Two weeks."})
    assert edited.json()["state"] == "edited"
    assert client.patch(f"/questions/{sensitive['id']}", json={"answer": "40k"}).status_code == 400


# --- Tracker ------------------------------------------------------------------------


def test_status_changes_are_logged_with_dates(client, profile, demo_jobs, queue, db):
    app_id = _save(client, _job(db))
    for status_ in ("preparing", "applied", "interview"):
        assert client.patch(f"/applications/{app_id}", json={"status": status_}).status_code == 200
    pack = client.get(f"/applications/{app_id}").json()
    assert [e["to_status"] for e in pack["events"]] == [
        "saved",
        "preparing",
        "applied",
        "interview",
    ]
    assert pack["application"]["applied_at"] is not None
    assert all(e["created_at"] for e in pack["events"])
    stats = client.get("/applications/stats").json()
    assert (
        stats["applications_sent"] == 1
        and stats["interviews"] == 1
        and stats["response_rate"] == 1.0
    )


def test_saving_twice_returns_the_same_application(client, profile, demo_jobs, db):
    job = _job(db)
    first = client.post("/applications", json={"job_id": str(job.id)})
    second = client.post("/applications", json={"job_id": str(job.id)})
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]


def test_applying_twice_to_the_same_job_is_warned(client, profile, demo_jobs, queue, db):
    original = _job(db)
    first = _save(client, original)
    client.patch(f"/applications/{first}", json={"status": "applied"})

    # The same job pasted in by hand is a separate listing with the same dedupe key.
    text = "\n".join(
        [
            original.title,
            f"Company: {original.company}",
            original.location,
            "",
            original.description,
        ]
    )
    imp = client.post("/jobs/import", json={"text": text}).json()
    pasted_id = client.get(f"/jobs/import/{imp['id']}").json()["job_id"]
    pasted = db.get(Job, pasted_id)
    db.refresh(pasted)
    pasted.location = original.location  # keep the key identical for the check
    pasted.dedupe_key = original.dedupe_key
    db.commit()
    second = client.post("/applications", json={"job_id": pasted_id}).json()["id"]

    warned = client.patch(f"/applications/{second}", json={"status": "applied"})
    assert warned.status_code == 409
    assert warned.json()["detail"]["code"] == "duplicate"
    assert warned.json()["detail"]["other_application_id"] == first
    forced = client.patch(f"/applications/{second}", json={"status": "applied", "force": True})
    assert forced.status_code == 200 and forced.json()["status"] == "applied"


def test_board_lists_applications_and_delete_removes_files(
    client, profile, demo_jobs, queue, db, storage
):
    app_id = _save(client, _job(db))
    client.post(f"/applications/{app_id}/documents", json={})
    cv = next(
        d for d in client.get(f"/applications/{app_id}").json()["documents"] if d["kind"] == "cv"
    )
    client.post(f"/documents/{cv['id']}/export")
    assert storage.list("users/")
    board = client.get("/applications").json()
    assert [a["id"] for a in board] == [app_id]
    assert client.delete(f"/applications/{app_id}").status_code == 204
    assert client.get("/applications").json() == []
    assert not [k for k in storage.list("users/") if "/documents/" in k]
    assert not db.scalars(select(ApplicationEvent)).all()


def test_other_users_cannot_reach_an_application(client, profile, demo_jobs, db):
    app_id = _save(client, _job(db))
    client.post("/auth/logout")
    client.post(
        "/auth/signup", json={"email": "b@example.org", "password": "y" * 12, "accept_terms": True}
    )
    assert client.get(f"/applications/{app_id}").status_code == 404
    assert client.patch(f"/applications/{app_id}", json={"status": "applied"}).status_code == 404
    assert json.loads(client.get("/applications").text) == []


def test_every_default_sensitive_question_is_caught_in_every_language():
    from app.services.screening import COMMON_QUESTIONS

    for lang, questions in COMMON_QUESTIONS.items():
        categories = [sensitive_question_category(q) for q in questions]
        assert categories[-2:] == ["work_authorisation", "salary"], lang
        assert categories[:-2] == [None] * (len(questions) - 2), lang


def test_skipping_straight_to_interview_counts_as_sent(client, profile, demo_jobs, queue, db):
    job = db.scalar(select(Job).where(Job.title == "Warehouse Shift Supervisor"))
    app_id = client.post("/applications", json={"job_id": str(job.id)}).json()["id"]
    resp = client.patch(f"/applications/{app_id}", json={"status": "interview"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["applied_at"] is not None
    stats = client.get("/applications/stats").json()
    assert stats["applications_sent"] == 1
    assert stats["interviews"] == 1
