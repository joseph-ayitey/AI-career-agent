from tests.conftest import PASSWORD


def test_signup_requires_accepting_terms(client):
    resp = client.post(
        "/auth/signup",
        json={"email": "a@example.org", "password": PASSWORD, "accept_terms": False},
    )
    assert resp.status_code == 400


def test_signup_rejects_short_password(client):
    resp = client.post(
        "/auth/signup",
        json={"email": "a@example.org", "password": "short", "accept_terms": True},
    )
    assert resp.status_code == 422


def test_signup_signs_in_and_normalises_email(client, signed_up):
    assert signed_up["email"] == "tester@example.org"
    me = client.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["id"] == signed_up["id"]


def test_duplicate_email_is_rejected(client, signed_up):
    resp = client.post(
        "/auth/signup",
        json={"email": "tester@example.org", "password": PASSWORD, "accept_terms": True},
    )
    assert resp.status_code == 409


def test_login_logout(client, signed_up):
    client.post("/auth/logout")
    assert client.get("/auth/me").status_code == 401

    bad = client.post("/auth/login", json={"email": "tester@example.org", "password": "wrong-pass"})
    assert bad.status_code == 401

    good = client.post("/auth/login", json={"email": "TESTER@example.org", "password": PASSWORD})
    assert good.status_code == 200
    assert client.get("/auth/me").status_code == 200


def test_unknown_email_gets_same_error_as_wrong_password(client):
    resp = client.post("/auth/login", json={"email": "nobody@example.org", "password": "x" * 12})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Email or password is incorrect"


def test_tampered_cookie_is_rejected(client, signed_up):
    # Replace the real cookie; setting a second one would send both.
    client.cookies.clear()
    client.cookies.set("session", "not-a-valid-token")
    assert client.get("/auth/me").status_code == 401
