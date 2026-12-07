"""F4: tailored documents, the claim check, export, versions."""

import json
import uuid

from sqlalchemy import select

from app.llm.client import LLMClient
from app.llm.pricing import Pricing
from app.llm.providers import ProviderResult
from app.models import Job


class ByPrompt:
    """Answers each prompt id with a scripted function of the prompt text."""

    name = "scripted"

    def __init__(self, responders: dict) -> None:
        self.responders = responders
        self.prompts: dict[str, list[str]] = {}

    def complete(self, *, model, system, messages, max_tokens, prompt_id=""):
        self.prompts.setdefault(prompt_id, []).append(messages[0].content)
        return ProviderResult(json.dumps(self.responders[prompt_id](messages[0].content)), 0, 0)


def _job(db, title="Warehouse Shift Supervisor"):
    return db.scalar(select(Job).where(Job.title == title))


def _save(client, job):
    resp = client.post("/applications", json={"job_id": str(job.id)})
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["id"]


def _pack(client, app_id):
    return client.get(f"/applications/{app_id}").json()


def _cv(pack):
    return next(d for d in pack["documents"] if d["kind"] == "cv")


def test_demo_documents_are_fully_supported_and_export(
    client, profile, demo_jobs, queue, db, storage
):
    app_id = _save(client, _job(db))
    assert client.post(f"/applications/{app_id}/documents", json={}).status_code == 202
    pack = _pack(client, app_id)
    assert pack["application"]["status"] == "preparing"
    assert {d["kind"] for d in pack["documents"]} == {"cv", "cover_letter"}
    for doc in pack["documents"]:
        assert doc["status"] == "ready", [c for c in doc["claims"] if c["status"] != "supported"]
        assert doc["claims"] and all(c["fact_ids"] for c in doc["claims"])
    cv = _cv(pack)
    texts = [b["text"] for b in cv["blocks"]]
    assert texts[0] == "Sam Example"  # header from contact details
    assert any(
        t.startswith("Warehouse Team Lead, Example Logistics · 03/2021 – present") for t in texts
    )

    exported = client.post(f"/documents/{cv['id']}/export")
    assert exported.status_code == 200, exported.text
    assert exported.json()["status"] == "exported"
    pdf = client.get(f"/documents/{cv['id']}/download?format=pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    docx = client.get(f"/documents/{cv['id']}/download?format=docx")
    assert docx.content.startswith(b"PK")

    # Exported documents are immutable: changes go into a new version.
    block = next(i for i, b in enumerate(cv["blocks"]) if b["source"] == "writer")
    assert (
        client.patch(f"/documents/{cv['id']}/blocks/{block}", json={"text": "x"}).status_code == 409
    )
    copy = client.post(f"/documents/{cv['id']}/new-version").json()
    assert copy["version"] == 2 and copy["status"] == "ready"


def test_planted_fabrications_are_caught_even_if_the_checker_approves(
    client, profile, demo_jobs, queue, db
):
    facts = {f["title"]: f["id"] for f in profile}
    lead = facts["Warehouse Team Lead"]

    def writer(_):
        return {
            "cv": {
                "summary": [
                    {"text": "Lead a team of six on the morning shift.", "fact_ids": [lead]},
                    {"text": "Managed a team of 50 people.", "fact_ids": [lead]},
                    {"text": "I hold a work permit valid until 2030.", "fact_ids": [lead]},
                    {"text": "Expert in Kubernetes.", "fact_ids": ["bogus"]},
                ],
                "roles": [{"role_id": lead, "bullets": []}],
                "skill_ids": [facts["Forklift driving"]],
            },
            "letter": [
                {
                    "sentences": [
                        {"text": "Lead a team of six on the morning shift.", "fact_ids": [lead]}
                    ]
                }
            ],
        }

    def lenient_checker(prompt):
        # An adversarially lenient checker: approves everything.
        sentences = json.loads(prompt.split("<sentences>")[1].split("</sentences>")[0])
        verdicts = []
        for s in sentences:
            ids = ["bogus"] if "Kubernetes" in s["text"] else [lead]
            verdicts.append({"n": s["n"], "fact_ids": ids, "supported": True})
        return {"verdicts": verdicts}

    provider = ByPrompt({"document.write": writer, "claim.check": lenient_checker})
    queue.llm = LLMClient(provider, Pricing())

    app_id = _save(client, _job(db))
    client.post(f"/applications/{app_id}/documents", json={})
    cv = _cv(_pack(client, app_id))
    assert cv["status"] == "needs_fixes"
    reasons = {c["text"]: (c["status"], c["reason"]) for c in cv["claims"]}
    assert reasons["Lead a team of six on the morning shift."] == ("supported", None)
    assert reasons["Managed a team of 50 people."] == ("unsupported", "number_not_in_facts")
    assert reasons["I hold a work permit valid until 2030."] == ("unsupported", "protected_topic")
    assert reasons["Expert in Kubernetes."] == ("unsupported", "unknown_fact")

    # Export is blocked while any claim is unsupported.
    blocked = client.post(f"/documents/{cv['id']}/export")
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "unsupported_claims"

    # The checker never saw the writer's own citations: only sentences and facts.
    assert all("fact_ids" not in p.split("<sentences>")[1] for p in provider.prompts["claim.check"])


def test_editing_a_sentence_rechecks_it(client, profile, demo_jobs, queue, db):
    app_id = _save(client, _job(db))
    client.post(f"/applications/{app_id}/documents", json={})
    cv = _cv(_pack(client, app_id))
    index = next(i for i, b in enumerate(cv["blocks"]) if b["kind"] == "paragraph")

    bad = client.patch(
        f"/documents/{cv['id']}/blocks/{index}", json={"text": "Managed 40 engineers at Google."}
    )
    assert bad.status_code == 200
    doc = client.get(f"/documents/{cv['id']}").json()
    assert doc["status"] == "needs_fixes"
    assert client.post(f"/documents/{cv['id']}/export").status_code == 409

    good = client.patch(
        f"/documents/{cv['id']}/blocks/{index}",
        json={"text": "Lead a team of six on the morning shift."},
    )
    assert good.status_code == 200
    assert client.get(f"/documents/{cv['id']}").json()["status"] == "ready"


def test_removing_unsupported_sentence_unblocks_export(client, profile, demo_jobs, queue, db):
    app_id = _save(client, _job(db))
    client.post(f"/applications/{app_id}/documents", json={})
    cv = _cv(_pack(client, app_id))
    index = next(i for i, b in enumerate(cv["blocks"]) if b["kind"] == "paragraph")
    client.patch(
        f"/documents/{cv['id']}/blocks/{index}", json={"text": "Managed 40 engineers at Google."}
    )
    doc = client.delete(f"/documents/{cv['id']}/blocks/{index}").json()
    assert doc["status"] == "ready"
    assert all(c["block_index"] < len(doc["blocks"]) for c in doc["claims"])
    assert client.post(f"/documents/{cv['id']}/export").status_code == 200


def test_profile_lines_cannot_be_edited_in_the_document(client, profile, demo_jobs, queue, db):
    app_id = _save(client, _job(db))
    client.post(f"/applications/{app_id}/documents", json={})
    cv = _cv(_pack(client, app_id))
    index = next(i for i, b in enumerate(cv["blocks"]) if b["kind"] == "role")
    assert (
        client.patch(f"/documents/{cv['id']}/blocks/{index}", json={"text": "CEO"}).status_code
        == 400
    )


def test_unverifying_a_fact_breaks_the_lines_built_from_it(client, profile, demo_jobs, queue, db):
    app_id = _save(client, _job(db))
    client.post(f"/applications/{app_id}/documents", json={})
    cv = _cv(_pack(client, app_id))
    role = next(f for f in profile if f["title"] == "Warehouse Team Lead")
    client.patch(f"/profile/facts/{role['id']}", json={"verified": False})
    client.post(f"/documents/{cv['id']}/recheck")
    doc = client.get(f"/documents/{cv['id']}").json()
    assert doc["status"] == "needs_fixes"
    role_claim = next(c for c in doc["claims"] if c["text"].startswith("Warehouse Team Lead,"))
    assert role_claim["reason"] == "unknown_fact"


def test_documents_need_verified_facts(client, signed_up, demo_jobs, queue, db):
    app_id = _save(client, _job(db))
    resp = client.post(f"/applications/{app_id}/documents", json={})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "no_verified_facts"


def test_spanish_job_gets_spanish_documents(client, profile, demo_jobs, queue, db):
    app_id = _save(client, _job(db, "Responsable de turno de almacén"))
    client.post(f"/applications/{app_id}/documents", json={})
    cv = _cv(_pack(client, app_id))
    assert cv["language"] == "es"
    assert "Experiencia" in [b["text"] for b in cv["blocks"]]


def test_cv_lists_every_confirmed_role_newest_first():
    """The writer picks which roles get bullets; the work history itself stays complete."""
    from app.models import ProfileFact
    from app.services.documents import CvDraft, RoleSection, Sentence, build_cv_blocks

    old = ProfileFact(
        id=uuid.uuid4(),
        fact_type="role",
        title="Café Assistant",
        start_date="2018",
        end_date="2020",
    )
    mid = ProfileFact(
        id=uuid.uuid4(),
        fact_type="role",
        title="Warehouse Operative",
        start_date="2020-06",
        end_date="2021-02",
    )
    now = ProfileFact(
        id=uuid.uuid4(),
        fact_type="role",
        title="Warehouse Team Lead",
        start_date="2021-03",
        end_date=None,
    )
    draft = CvDraft(
        roles=[
            RoleSection(
                role_id=str(old.id),
                bullets=[Sentence(text="Served customers.", fact_ids=[str(old.id)])],
            )
        ]
    )
    blocks = build_cv_blocks(draft, [old, now, mid], None, "en")
    roles = [b["text"].split(" · ")[0] for b in blocks if b["kind"] == "role"]
    assert roles == ["Warehouse Team Lead", "Warehouse Operative", "Café Assistant"]
    bullets = [b["text"] for b in blocks if b["kind"] == "bullet"]
    assert bullets == ["Served customers."]
    assert blocks[-1]["kind"] == "bullet"
