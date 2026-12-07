"""Export and deletion cover every table added in milestones 3 to 6."""

from sqlalchemy import func, select

from app.models import (
    Application,
    ApplicationEvent,
    Claim,
    ContactDetails,
    Document,
    Email,
    GmailAccount,
    Job,
    Match,
    ScreeningAnswer,
)
from tests.conftest import PASSWORD

PASTED = (
    "Night Stock Assistant\nCompany: Example Market\nBarcelona\n\nRequirements:\n- Stock management"
)


def _full_journey(client, db):
    client.put(
        "/profile/preferences",
        json={"locations": ["Barcelona"], "work_modes": ["onsite", "hybrid"]},
    )
    client.post("/jobs/matches/refresh")
    job = db.scalar(select(Job).where(Job.title == "Warehouse Shift Supervisor"))
    app_id = client.post("/applications", json={"job_id": str(job.id)}).json()["id"]
    client.post(f"/applications/{app_id}/documents", json={})
    cv = next(
        d for d in client.get(f"/applications/{app_id}").json()["documents"] if d["kind"] == "cv"
    )
    client.post(f"/documents/{cv['id']}/export")
    client.post(f"/applications/{app_id}/questions/draft")
    client.patch(f"/applications/{app_id}", json={"status": "applied"})
    client.post("/jobs/import", json={"text": PASTED})
    client.post("/account/consents", json={"consent_type": "gmail_access", "granted": True})
    client.post("/gmail/connect-demo")


def test_export_includes_job_search_data(client, profile, demo_jobs, queue, db):
    _full_journey(client, db)
    data = client.get("/account/export").json()
    assert data["contact_details"]["full_name"] == "Sam Example"
    assert data["matches"] and data["applications"] and data["documents"]
    assert data["applications"][0]["history"]
    assert data["screening_answers"] and data["emails"]
    assert data["gmail"]["demo"] is True
    assert "token" not in str(data["gmail"])


def test_deleting_the_account_removes_everything(client, profile, demo_jobs, queue, db, storage):
    _full_journey(client, db)
    assert storage.list("users/")
    resp = client.post("/account/delete", json={"password": PASSWORD})
    assert resp.status_code == 204
    for model in (
        Application,
        ApplicationEvent,
        Claim,
        ContactDetails,
        Document,
        Email,
        GmailAccount,
        Match,
        ScreeningAnswer,
    ):
        assert db.scalar(select(func.count()).select_from(model)) == 0, model.__name__
    # The pasted (private) job goes too; shared public listings stay.
    assert (
        db.scalar(select(func.count()).select_from(Job).where(Job.owner_user_id.is_not(None))) == 0
    )
    assert db.scalar(select(func.count()).select_from(Job)) > 0
    assert storage.list("users/") == []
