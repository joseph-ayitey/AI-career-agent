"""Approve-and-send: replies and applications by email, only after explicit approval."""

import email
from email import policy

from sqlalchemy import select

from app.models import AuditLog, GmailAccount, OutgoingEmail
from tests.test_documents import _job, _pack, _save

APPLY_BY_EMAIL = "Mozo/a de almacén (temporal)"


def _connect_demo(client):
    client.post("/account/consents", json={"consent_type": "gmail_access", "granted": True})
    assert client.post("/gmail/connect-demo").status_code == 202


def _exported_pack(client, db, title=APPLY_BY_EMAIL):
    app_id = _save(client, _job(db, title))
    assert client.post(f"/applications/{app_id}/documents", json={}).status_code == 202
    for doc in _pack(client, app_id)["documents"]:
        resp = client.post(f"/documents/{doc['id']}/export")
        assert resp.status_code == 200, resp.text
    return app_id


def test_job_detail_lists_the_address_to_apply_to(client, profile, demo_jobs, db):
    job = _job(db, APPLY_BY_EMAIL)
    detail = client.get(f"/jobs/{job.id}").json()
    assert detail["apply_emails"] == ["rrhh@logisticamediterranea.example"]
    other = client.get(f"/jobs/{_job(db).id}").json()
    assert other["apply_emails"] == []


def test_apply_by_email_needs_exported_documents(client, profile, demo_jobs, queue, db):
    app_id = _save(client, _job(db, APPLY_BY_EMAIL))
    resp = client.post(f"/applications/{app_id}/email")
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "export_first"


def test_application_email_is_sent_only_after_approval(
    client, profile, demo_jobs, queue, db, storage
):
    app_id = _exported_pack(client, db)
    _connect_demo(client)

    draft = client.post(f"/applications/{app_id}/email").json()
    assert draft["status"] == "draft"
    assert draft["to_address"] == "rrhh@logisticamediterranea.example"
    assert draft["subject"].startswith("Candidatura:")  # Spanish job, Spanish email
    assert "Sam Example" in draft["body"]
    assert {a["kind"] for a in draft["attachments"]} == {"cv", "cover_letter"}
    assert queue.sender.sent == []  # creating a draft sends nothing

    # Without the explicit confirmation nothing is sent.
    assert client.post(f"/outbox/{draft['id']}/send", json={}).status_code == 422
    assert client.post(f"/outbox/{draft['id']}/send", json={"confirm": False}).status_code == 422
    assert queue.sender.sent == []

    edited = client.patch(
        f"/outbox/{draft['id']}", json={"body": draft["body"] + "\n\nTel. +34 600 000 000"}
    ).json()
    assert edited["body"].endswith("+34 600 000 000")

    assert client.post(f"/outbox/{draft['id']}/send", json={"confirm": True}).status_code == 202
    assert len(queue.sender.sent) == 1
    msg = email.message_from_bytes(queue.sender.sent[0], policy=policy.default)
    assert msg["To"] == "rrhh@logisticamediterranea.example"
    assert "+34 600 000 000" in msg.get_body(("plain",)).get_content()
    pdfs = [p for p in msg.iter_attachments() if p.get_content_type() == "application/pdf"]
    assert len(pdfs) == 2 and all(p.get_content().startswith(b"%PDF") for p in pdfs)

    sent = client.get(f"/outbox?application_id={app_id}").json()[0]
    assert sent["status"] == "sent" and sent["sent_at"]
    pack = _pack(client, app_id)
    assert pack["application"]["status"] == "applied"
    assert pack["events"][-1]["source"] == "email"

    # Sent emails can't be edited, re-sent or deleted.
    assert client.patch(f"/outbox/{draft['id']}", json={"body": "x"}).status_code == 409
    assert client.post(f"/outbox/{draft['id']}/send", json={"confirm": True}).status_code == 409
    assert client.delete(f"/outbox/{draft['id']}").status_code == 409

    # The audit log holds ids, never the text.
    details = [a.details for a in db.scalars(select(AuditLog)) if a.action.startswith("email.")]
    assert details and all("+34" not in str(d) for d in details)


def test_reply_with_placeholders_is_not_sent(client, profile, demo_jobs, queue, db):
    titles = [
        "Warehouse Shift Supervisor",
        "Customer Service Agent, Arabic and Spanish",
        "Junior Frontend Developer (React)",
    ]
    for title in titles:
        app_id = _save(client, _job(db, title))
        client.patch(f"/applications/{app_id}", json={"status": "applied"})
    _connect_demo(client)
    invite = next(e for e in client.get("/emails").json() if e["category"] == "interview_invite")
    assert "[" in invite["draft_reply"]

    draft = client.post(f"/emails/{invite['id']}/reply").json()
    assert draft["subject"].startswith("Re: ")
    assert draft["to_address"].endswith(".example")
    blocked = client.post(f"/outbox/{draft['id']}/send", json={"confirm": True})
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "placeholders"

    body = "Hello,\n\nThank you, I would be glad to attend. Tuesday morning suits me.\n\nSam"
    client.patch(f"/outbox/{draft['id']}", json={"body": body})
    assert client.post(f"/outbox/{draft['id']}/send", json={"confirm": True}).status_code == 202
    msg = email.message_from_bytes(queue.sender.sent[0], policy=policy.default)
    # The reply lands in the same conversation.
    assert msg["In-Reply-To"] == invite_message_id(db, invite["id"])
    assert client.get("/outbox").json()[0]["status"] == "sent"


def invite_message_id(db, email_id):
    from app.models import Email

    return db.get(Email, email_id).rfc_message_id


def test_cannot_send_without_send_permission(client, profile, demo_jobs, queue, db):
    app_id = _exported_pack(client, db)
    _connect_demo(client)
    account = db.get(GmailAccount, client.get("/auth/me").json()["id"])
    account.demo = False  # a real Gmail connection that only granted read access
    account.can_send = False
    db.commit()
    assert client.get("/gmail/status").json()["can_send"] is False
    draft = client.post(f"/applications/{app_id}/email").json()
    resp = client.post(f"/outbox/{draft['id']}/send", json={"confirm": True})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "cannot_send"


def test_daily_sending_limit(client, profile, demo_jobs, queue, db, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "outbox_daily_limit", 1)
    _connect_demo(client)
    first = client.post(f"/applications/{_exported_pack(client, db)}/email").json()
    assert client.post(f"/outbox/{first['id']}/send", json={"confirm": True}).status_code == 202
    second_app = _exported_pack(client, db, "Encargado/a de cafetería")
    second = client.post(f"/applications/{second_app}/email").json()
    resp = client.post(f"/outbox/{second['id']}/send", json={"confirm": True})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "daily_limit"


def test_disconnecting_deletes_outgoing_emails(client, profile, demo_jobs, queue, db):
    app_id = _exported_pack(client, db)
    _connect_demo(client)
    client.post(f"/applications/{app_id}/email")
    assert client.delete("/gmail").status_code == 204
    assert db.scalars(select(OutgoingEmail)).all() == []


def test_other_users_cannot_touch_my_drafts(client, profile, demo_jobs, queue, db):
    app_id = _exported_pack(client, db)
    _connect_demo(client)
    draft = client.post(f"/applications/{app_id}/email").json()
    client.post("/auth/logout")
    client.post(
        "/auth/signup",
        json={
            "email": "other@example.org",
            "password": "another long password",
            "accept_terms": True,
        },
    )
    assert client.patch(f"/outbox/{draft['id']}", json={"body": "x"}).status_code == 404
    assert client.post(f"/outbox/{draft['id']}/send", json={"confirm": True}).status_code == 404
    assert client.get("/outbox").json() == []


def test_suggestions_disappear_once_the_application_moved_on(client, profile, demo_jobs, queue, db):
    app_id = _exported_pack(client, db)
    _connect_demo(client)
    ack = next(e for e in client.get("/emails").json() if e["application_id"] == app_id)
    assert ack["suggestion_state"] == "pending"
    assert client.get("/applications").json()[0]["pending_suggestions"] == 1

    draft = client.post(f"/applications/{app_id}/email").json()
    client.post(f"/outbox/{draft['id']}/send", json={"confirm": True})
    ack = next(e for e in client.get("/emails").json() if e["id"] == ack["id"])
    assert ack["suggestion_state"] == "outdated"
    assert client.get("/applications").json()[0]["pending_suggestions"] == 0
