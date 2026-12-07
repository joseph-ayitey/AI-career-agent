"""F7: Gmail connection, filtering, sorting, drafts, suggestions, disconnect."""

import base64
import uuid
from datetime import UTC, datetime

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import func, select

from app.config import get_settings
from app.crypto import decrypt_token, encrypt_token
from app.models import Email, GmailAccount, Job, User
from app.services import gmail as gmail_service
from app.services.gmail import MessageMeta, make_state, matches_job_search, read_state


@pytest.fixture
def gmail_consent(client, signed_up):
    resp = client.post("/account/consents", json={"consent_type": "gmail_access", "granted": True})
    assert resp.status_code == 201


def _applied(client, db, *titles):
    ids = []
    for title in titles:
        job = db.scalar(select(Job).where(Job.title == title))
        app_id = client.post("/applications", json={"job_id": str(job.id)}).json()["id"]
        client.patch(f"/applications/{app_id}", json={"status": "applied"})
        ids.append(app_id)
    return ids


def test_connect_needs_consent(client, signed_up, queue):
    assert client.post("/gmail/connect-demo").status_code == 403
    assert client.post("/gmail/connect").status_code == 403


def test_real_gmail_needs_server_setup(client, gmail_consent):
    resp = client.post("/gmail/connect")
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "google_not_configured"


def test_demo_inbox_sorts_filters_drafts_and_suggests(client, profile, demo_jobs, queue, db):
    client.post("/account/consents", json={"consent_type": "gmail_access", "granted": True})
    _applied(
        client,
        db,
        "Warehouse Shift Supervisor",
        "Junior Frontend Developer (React)",
        "Customer Service Agent, Arabic and Spanish",
        "Data Analyst",
    )
    assert client.post("/gmail/connect-demo").status_code == 202

    emails = client.get("/emails").json()
    subjects = [e["subject"] for e in emails]
    # The newsletter fails the job-search filter and is never stored.
    assert not any("deals" in s.lower() for s in subjects)
    assert db.scalar(select(func.count()).select_from(Email)) == len(emails) == 5
    by_cat = {e["category"]: e for e in emails}
    assert set(by_cat) == {
        "acknowledgement",
        "interview_invite",
        "information_request",
        "rejection",
        "recruiter_outreach",
    }
    # Drafts only for invites and information requests; never sent.
    assert (
        by_cat["interview_invite"]["draft_reply"] and by_cat["information_request"]["draft_reply"]
    )
    assert by_cat["rejection"]["draft_reply"] is None
    # Rejection is linked to its application and suggests a status change.
    rejection = by_cat["rejection"]
    assert rejection["application_id"] and rejection["suggested_status"] == "rejected"
    assert rejection["suggestion_state"] == "pending"
    # Only a short preview is stored.
    assert all(len(e["snippet"]) <= 600 for e in emails)

    accepted = client.post(f"/emails/{rejection['id']}/suggestion", json={"accept": True}).json()
    assert accepted["suggestion_state"] == "accepted"
    pack = client.get(f"/applications/{rejection['application_id']}").json()
    assert pack["application"]["status"] == "rejected"
    assert pack["events"][-1] == {**pack["events"][-1], "to_status": "rejected", "source": "email"}

    # A second sync stores nothing twice.
    db.get(GmailAccount, uuid.UUID(client.get("/auth/me").json()["id"])).last_sync_at = None
    db.commit()
    queue.enqueue("gmail.sync", client.get("/auth/me").json()["id"])
    assert len(client.get("/emails").json()) == 5


def test_corrections_are_counted(client, profile, demo_jobs, queue, db):
    client.post("/account/consents", json={"consent_type": "gmail_access", "granted": True})
    _applied(client, db, "Warehouse Shift Supervisor")
    client.post("/gmail/connect-demo")
    email = client.get("/emails").json()[0]
    fixed = client.patch(f"/emails/{email['id']}", json={"category": "other"}).json()
    assert fixed["category"] == "other" and fixed["corrected"] is True
    stats = client.get("/emails/stats").json()
    assert stats["corrected"] == 1 and stats["sorted"] >= 1


def test_disconnect_deletes_all_email_data(client, profile, demo_jobs, queue, db):
    client.post("/account/consents", json={"consent_type": "gmail_access", "granted": True})
    _applied(client, db, "Warehouse Shift Supervisor")
    client.post("/gmail/connect-demo")
    assert client.get("/emails").json()
    assert client.delete("/gmail").status_code == 204
    assert db.scalar(select(func.count()).select_from(Email)) == 0
    assert db.scalar(select(func.count()).select_from(GmailAccount)) == 0
    assert client.get("/gmail/status").json()["connected"] is False


def test_withdrawing_consent_disconnects(client, profile, demo_jobs, queue, db):
    client.post("/account/consents", json={"consent_type": "gmail_access", "granted": True})
    _applied(client, db, "Warehouse Shift Supervisor")
    client.post("/gmail/connect-demo")
    client.post("/account/consents", json={"consent_type": "gmail_access", "granted": False})
    assert db.scalar(select(func.count()).select_from(Email)) == 0
    assert db.scalar(select(func.count()).select_from(GmailAccount)) == 0


def test_real_token_is_revoked_on_disconnect_and_stored_encrypted(
    client, gmail_consent, queue, db, monkeypatch
):
    monkeypatch.setattr(get_settings(), "gmail_token_key", Fernet.generate_key().decode())
    user_id = uuid.UUID(client.get("/auth/me").json()["id"])
    blob = encrypt_token("refresh-token-123")
    db.add(GmailAccount(user_id=user_id, google_email="me@example.org", token_encrypted=blob))
    db.commit()
    assert b"refresh-token-123" not in blob
    assert decrypt_token(blob) == "refresh-token-123"
    client.delete("/gmail")
    task, args = queue.calls[-1]
    assert task == "gmail.revoke"
    assert decrypt_token(base64.b64decode(args[0])) == "refresh-token-123"


def test_only_read_only_scope_is_accepted(db, signed_up, monkeypatch):
    monkeypatch.setattr(get_settings(), "gmail_token_key", Fernet.generate_key().decode())
    revoked = []
    monkeypatch.setattr(
        gmail_service,
        "_post",
        lambda url, data: {
            "access_token": "a",
            "refresh_token": "r",
            "scope": f"{gmail_service.SCOPE} https://www.googleapis.com/auth/gmail.send",
        },
    )
    monkeypatch.setattr(gmail_service, "revoke", lambda token: revoked.append(token))
    user = db.scalar(select(User))
    with pytest.raises(gmail_service.GmailError):
        gmail_service.connect_with_code(db, user.id, "code")
    assert revoked == ["r"]
    assert db.get(GmailAccount, user.id) is None


def test_send_scope_is_accepted_only_when_sending_is_switched_on(db, signed_up, monkeypatch):
    monkeypatch.setattr(get_settings(), "gmail_token_key", Fernet.generate_key().decode())
    monkeypatch.setattr(get_settings(), "gmail_allow_send", True)
    send = "https://www.googleapis.com/auth/gmail.send"
    assert "gmail.send" in gmail_service.auth_url(uuid.uuid4())
    granted = {"scope": f"{gmail_service.SCOPE} {send}"}
    monkeypatch.setattr(
        gmail_service,
        "_post",
        lambda url, data: {"access_token": "a", "refresh_token": "r", **granted},
    )
    monkeypatch.setattr(gmail_service.GmailApi, "get", lambda self, url, params=None: {})
    revoked = []
    monkeypatch.setattr(gmail_service, "revoke", lambda token: revoked.append(token))
    user = db.scalar(select(User))
    gmail_service.connect_with_code(db, user.id, "code")
    assert db.get(GmailAccount, user.id).can_send is True

    # Anything wider than read and send is still refused.
    granted["scope"] += " https://mail.google.com/"
    with pytest.raises(gmail_service.GmailError):
        gmail_service.connect_with_code(db, user.id, "code")
    assert revoked == ["r"]


def test_oauth_state_is_bound_to_the_user():
    uid = uuid.uuid4()
    assert read_state(make_state(uid)) == uid
    assert read_state("not-a-token") is None


def test_callback_rejects_someone_elses_state(client, gmail_consent, queue):
    resp = client.get(
        f"/gmail/callback?code=abc&state={make_state(uuid.uuid4())}", follow_redirects=False
    )
    assert resp.status_code == 303 and resp.headers["location"].endswith("gmail=failed")
    assert not any(t == "gmail.connect" for t, _ in queue.calls)
    me = client.get("/auth/me").json()["id"]
    ok = client.get(
        f"/gmail/callback?code=abc&state={make_state(uuid.UUID(me))}", follow_redirects=False
    )
    assert ok.headers["location"].endswith("gmail=connecting")
    assert queue.calls[-1] == ("gmail.connect", (me, "abc"))


def _meta(sender, subject, snippet=""):
    return MessageMeta("1", None, sender, subject, snippet, datetime.now(UTC))


@pytest.mark.parametrize(
    ("meta", "expected"),
    [
        (_meta("Careers <jobs@acme.example>", "Your application to Acme"), True),
        (_meta("noreply@northportlogistics.example", "Hello"), True),  # tracked company
        (_meta("Ana <ana@x.example>", "Entrevista para el puesto"), True),
        (_meta("Shop <deals@shop.example>", "Weekly deals"), False),
        (_meta("Mum <mum@family.example>", "Dinner on Sunday?"), False),
    ],
)
def test_job_search_filter(meta, expected):
    assert matches_job_search(meta, ["Northport Logistics (demo)"]) is expected
