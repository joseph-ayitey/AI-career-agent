"""Milestone 1 'done when': a user signs up, gives consent, and deletes their account
with all data removed."""

import uuid

from sqlalchemy import func, select

from app.models import AuditLog, Consent, User
from app.storage import user_prefix
from tests.conftest import PASSWORD


def _consents(client):
    return {c["consent_type"]: c["granted"] for c in client.get("/account/consents").json()}


def test_terms_consent_recorded_at_signup(client, signed_up):
    assert _consents(client) == {"terms": True}


def test_consent_grant_and_withdraw_keeps_history(client, signed_up, db):
    assert (
        client.post(
            "/account/consents", json={"consent_type": "cv_processing", "granted": True}
        ).status_code
        == 201
    )
    client.post("/account/consents", json={"consent_type": "cv_processing", "granted": False})

    assert _consents(client) == {"terms": True, "cv_processing": False}
    user_id = uuid.UUID(signed_up["id"])
    history = db.scalar(select(func.count()).select_from(Consent).where(Consent.user_id == user_id))
    assert history == 3  # terms + grant + withdrawal


def test_terms_cannot_be_withdrawn_alone(client, signed_up):
    resp = client.post("/account/consents", json={"consent_type": "terms", "granted": False})
    assert resp.status_code == 400


def test_unknown_consent_type_rejected(client, signed_up):
    resp = client.post("/account/consents", json={"consent_type": "selling_data", "granted": True})
    assert resp.status_code == 422


def test_export_contains_user_consents_and_files(client, signed_up, storage):
    user_id = uuid.UUID(signed_up["id"])
    storage.put(f"{user_prefix(user_id)}cv/original.pdf", b"%PDF", "application/pdf")

    data = client.get("/account/export").json()
    assert data["user"]["email"] == "tester@example.org"
    assert [c["consent_type"] for c in data["consents"]] == ["terms"]
    assert data["files"] == [f"{user_prefix(user_id)}cv/original.pdf"]
    assert any(a["action"] == "user.signup" for a in data["activity"])


def test_delete_requires_correct_password(client, signed_up):
    resp = client.post("/account/delete", json={"password": "wrong-password"})
    assert resp.status_code == 401
    assert client.get("/auth/me").status_code == 200


def test_delete_removes_all_personal_data(client, signed_up, storage, db):
    user_id = uuid.UUID(signed_up["id"])
    other_id = uuid.uuid4()
    storage.put(f"{user_prefix(user_id)}cv/original.pdf", b"%PDF", "application/pdf")
    storage.put(f"{user_prefix(other_id)}cv/original.pdf", b"%PDF", "application/pdf")
    client.post("/account/consents", json={"consent_type": "cv_processing", "granted": True})

    resp = client.post("/account/delete", json={"password": PASSWORD})
    assert resp.status_code == 204

    # Session ends and the account is gone.
    assert client.get("/auth/me").status_code == 401
    assert db.get(User, user_id) is None
    assert db.scalar(select(func.count()).select_from(Consent)) == 0

    # Only this user's files are removed.
    assert storage.list(user_prefix(user_id)) == []
    assert storage.list(user_prefix(other_id)) != []

    # Audit rows survive for cost accounting, but carry no link to the person.
    rows = db.scalars(select(AuditLog)).all()
    assert rows, "audit history should be kept"
    assert all(r.user_id is None for r in rows)
    assert all(r.details == {} for r in rows)

    # The email can be used again for a fresh account.
    again = client.post(
        "/auth/signup",
        json={"email": "tester@example.org", "password": PASSWORD, "accept_terms": True},
    )
    assert again.status_code == 201


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_s3_encrypts_objects_unless_turned_off(monkeypatch):
    """Production writes must ask S3 for encryption at rest; only local dev turns it off."""
    from app.config import get_settings
    from app.storage import S3Storage

    calls = []

    class FakeClient:
        def put_object(self, **kwargs):
            calls.append(kwargs)

    def build(sse):
        monkeypatch.setattr(get_settings(), "s3_server_side_encryption", sse)
        monkeypatch.setattr(S3Storage, "_ensure_bucket", lambda self: None)
        storage = S3Storage()
        storage.client = FakeClient()
        storage.put("users/x/cv/a.pdf", b"%PDF", "application/pdf")

    build("AES256")
    build("")
    assert calls[0]["ServerSideEncryption"] == "AES256"
    assert "ServerSideEncryption" not in calls[1]
