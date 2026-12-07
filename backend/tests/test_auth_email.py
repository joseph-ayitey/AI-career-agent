"""Email verification, password reset, password change and sign-in rate limits."""

import re

from sqlalchemy import select

from app.models import AuthToken
from tests.conftest import PASSWORD


def _link_token(mail) -> str:
    return re.search(r"token=([A-Za-z0-9_\-]+)", mail.text).group(1)


def _signup(client, email="sam@example.org", language="en"):
    resp = client.post(
        "/auth/signup",
        json={"email": email, "password": PASSWORD, "accept_terms": True, "language": language},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_signup_sends_a_verification_link_that_works_once(client, queue, db):
    user = _signup(client)
    assert user["email_verified"] is False
    assert len(queue.mailer.sent) == 1
    mail = queue.mailer.sent[0]
    assert mail.to == "sam@example.org"
    assert "/verify-email?token=" in mail.text

    token = _link_token(mail)
    # Only a hash is stored.
    assert token not in {t.token_hash for t in db.scalars(select(AuthToken))}

    resp = client.post("/auth/verify-email", json={"token": token})
    assert resp.status_code == 200
    assert resp.json()["email_verified"] is True
    assert client.get("/auth/me").json()["email_verified"] is True

    again = client.post("/auth/verify-email", json={"token": token})
    assert again.status_code == 400
    assert again.json()["detail"]["code"] == "invalid_token"


def test_verification_email_is_in_the_users_language(client, queue):
    _signup(client, language="es")
    assert queue.mailer.sent[0].subject.startswith("Confirma tu correo")


def test_resending_replaces_the_old_link(client, queue):
    _signup(client)
    first = _link_token(queue.mailer.sent[0])
    assert client.post("/auth/resend-verification").status_code == 202
    second = _link_token(queue.mailer.sent[1])
    assert client.post("/auth/verify-email", json={"token": first}).status_code == 400
    assert client.post("/auth/verify-email", json={"token": second}).status_code == 200
    # Already verified: nothing more is sent.
    assert client.post("/auth/resend-verification").json() == {"queued": False}
    assert len(queue.mailer.sent) == 2


def test_forgot_password_does_not_reveal_whether_an_account_exists(client, queue):
    _signup(client)
    client.post("/auth/logout")
    sent_before = len(queue.mailer.sent)
    unknown = client.post("/auth/forgot-password", json={"email": "nobody@example.org"})
    known = client.post("/auth/forgot-password", json={"email": "SAM@example.org"})
    assert unknown.status_code == known.status_code == 202
    assert unknown.json() == known.json()
    assert len(queue.mailer.sent) == sent_before + 1


def test_password_reset_changes_password_and_ends_old_sessions(client, queue):
    _signup(client)
    old_cookie = client.cookies.get("session")
    client.post("/auth/forgot-password", json={"email": "sam@example.org"})
    token = _link_token(queue.mailer.sent[-1])

    new_password = "a completely new password"
    resp = client.post("/auth/reset-password", json={"token": token, "password": new_password})
    assert resp.status_code == 200
    assert resp.json()["email_verified"] is True  # the link proved the address
    assert client.get("/auth/me").status_code == 200  # the new session works

    # A session from before the reset no longer works.
    new_cookie = client.cookies.get("session")
    client.cookies.clear()
    client.cookies.set("session", old_cookie)
    assert client.get("/auth/me").status_code == 401
    client.cookies.clear()
    client.cookies.set("session", new_cookie)
    assert client.get("/auth/me").status_code == 200

    # The link works only once, and the old password is gone.
    assert (
        client.post("/auth/reset-password", json={"token": token, "password": new_password})
    ).status_code == 400
    assert (
        client.post("/auth/login", json={"email": "sam@example.org", "password": PASSWORD})
    ).status_code == 401
    assert (
        client.post("/auth/login", json={"email": "sam@example.org", "password": new_password})
    ).status_code == 200


def test_expired_reset_link_is_refused(client, queue, db):
    from datetime import UTC, datetime, timedelta

    _signup(client)
    client.post("/auth/forgot-password", json={"email": "sam@example.org"})
    token = _link_token(queue.mailer.sent[-1])
    for row in db.scalars(select(AuthToken)):
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    resp = client.post("/auth/reset-password", json={"token": token, "password": "x" * 12})
    assert resp.status_code == 400


def test_change_password_needs_the_current_one(client, signed_up):
    bad = client.put(
        "/account/password",
        json={"current_password": "wrong password!", "new_password": "another long password"},
    )
    assert bad.status_code == 401
    ok = client.put(
        "/account/password",
        json={"current_password": PASSWORD, "new_password": "another long password"},
    )
    assert ok.status_code == 200
    assert client.get("/auth/me").status_code == 200


def test_login_is_rate_limited_per_account(client, signed_up):
    client.post("/auth/logout")
    codes = [
        client.post(
            "/auth/login", json={"email": "tester@example.org", "password": "wrong password"}
        ).status_code
        for _ in range(11)
    ]
    assert codes[:10] == [401] * 10
    assert codes[10] == 429
    # Even the right password waits until the window passes.
    right = client.post("/auth/login", json={"email": "tester@example.org", "password": PASSWORD})
    assert right.status_code == 429
    assert right.json()["detail"]["code"] == "too_many_attempts"


def test_signup_is_rate_limited_per_address(client):
    codes = [
        client.post(
            "/auth/signup",
            json={"email": f"user{i}@example.org", "password": PASSWORD, "accept_terms": True},
        ).status_code
        for i in range(11)
    ]
    assert codes.count(201) == 10
    assert codes[-1] == 429


def test_signup_queues_the_email_for_the_worker(client, recorded):
    _signup(client)
    assert recorded.calls[0][0] == "mail.verify"
