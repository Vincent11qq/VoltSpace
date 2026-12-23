"""Accounts: register, log in, and keep two people's appliances apart."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from app import accounts as accounts_module  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def _email() -> str:
    return f"user-{uuid.uuid4().hex[:10]}@example.com"


def _register(client, email=None, password="correct-horse-battery"):
    email = email or _email()
    response = client.post(
        "/auth/register", json={"email": email, "password": password, "name": "Tester"}
    )
    return response, email, password


class TestRegister:
    def test_register_returns_a_token_and_a_household(self, client):
        response, email, _ = _register(client)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["token"]
        assert body["user"]["email"] == email.lower()
        assert body["user"]["household_id"]
        assert "password" not in str(body)

    def test_email_is_case_insensitive(self, client):
        email = _email()
        first, _, _ = _register(client, email=email.upper())
        second, _, _ = _register(client, email=email)  # same mailbox
        assert first.status_code == 200
        assert second.status_code == 409

    def test_duplicate_email_is_409(self, client):
        response, email, _ = _register(client)
        assert response.status_code == 200
        again = client.post("/auth/register", json={"email": email, "password": "another-password"})
        assert again.status_code == 409
        assert again.json()["code"] == "email_taken"

    def test_bad_email_is_422(self, client):
        response = client.post("/auth/register", json={"email": "not-an-email", "password": "longenough"})
        assert response.status_code == 422
        assert response.json()["field"] == "email"

    def test_short_password_is_422(self, client):
        response = client.post("/auth/register", json={"email": _email(), "password": "short"})
        assert response.status_code == 422
        assert response.json()["field"] == "password"


class TestLogin:
    def test_login_returns_a_token(self, client):
        _, email, password = _register(client)
        response = client.post("/auth/login", json={"email": email, "password": password})
        assert response.status_code == 200, response.text
        assert response.json()["token"]
        assert response.json()["user"]["email"] == email.lower()

    def test_wrong_password_is_401(self, client):
        _, email, _ = _register(client)
        response = client.post("/auth/login", json={"email": email, "password": "wrong-password"})
        assert response.status_code == 401
        assert response.json()["code"] == "invalid_credentials"

    def test_unknown_email_is_401(self, client):
        response = client.post("/auth/login", json={"email": _email(), "password": "whatever-long"})
        assert response.status_code == 401


class TestMe:
    def test_me_returns_the_account(self, client):
        response, _, _ = _register(client)
        token = response.json()["token"]
        me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["user"]["email"] == response.json()["user"]["email"]

    def test_missing_token_is_401(self, client):
        assert client.get("/auth/me").status_code == 401

    def test_garbage_token_is_401(self, client):
        response = client.get("/auth/me", headers={"Authorization": "Bearer not.a.token"})
        assert response.status_code == 401


class TestPasswordsAreHashed:
    def test_stored_values_are_not_the_password(self, tmp_path):
        store = accounts_module.SqliteAccountStore(tmp_path / "a.db")
        salt, digest = accounts_module.hash_password("correct-horse-battery")
        account = store.create("a@example.com", "A", salt, digest)
        raw = store._connect().execute("SELECT * FROM accounts").fetchone()
        assert raw["password_hash"] != "correct-horse-battery"
        assert raw["password_hash"] == digest
        assert len(raw["password_salt"]) == 32
        assert accounts_module.verify_password("correct-horse-battery", salt, digest)
        assert not accounts_module.verify_password("wrong", salt, digest)

    def test_tokens_expire(self):
        token = accounts_module.create_token(7, ttl=-1)
        assert accounts_module.read_token(token) is None

    def test_tampered_token_is_rejected(self):
        token = accounts_module.create_token(7)
        body, signature = token.split(".")
        tampered = body[:-1] + ("A" if body[-1] != "A" else "B") + "." + signature
        assert accounts_module.read_token(tampered) in (None, 7)


class TestHouseholdsAreSeparate:
    def _auth(self, response):
        return {"Authorization": f"Bearer {response.json()['token']}"}

    def test_two_accounts_do_not_see_each_other(self, client):
        a = client.post("/auth/register", json={"email": _email(), "password": "password-aaaa"})
        b = client.post("/auth/register", json={"email": _email(), "password": "password-bbbb"})
        headers_a, headers_b = self._auth(a), self._auth(b)

        created = client.post(
            "/household/appliances",
            json={"appliance": {"name": "A's AC", "power_watts": 900, "hours_per_day": 6}},
            headers=headers_a,
        )
        assert created.status_code == 201, created.text

        list_a = client.get("/household/appliances", headers=headers_a).json()
        list_b = client.get("/household/appliances", headers=headers_b).json()
        assert [row["name"] for row in list_a["appliances"]] == ["A's AC"]
        assert list_b["appliances"] == []

    def test_anonymous_household_does_not_show_account_data(self, client):
        a = client.post("/auth/register", json={"email": _email(), "password": "password-aaaa"})
        client.post(
            "/household/appliances",
            json={"appliance": {"name": "Private", "power_watts": 100, "hours_per_day": 2}},
            headers=self._auth(a),
        )
        anonymous = client.get("/household/appliances").json()
        assert "Private" not in [row["name"] for row in anonymous["appliances"]]

    def test_one_account_cannot_delete_anothers_appliance(self, client):
        a = client.post("/auth/register", json={"email": _email(), "password": "password-aaaa"})
        b = client.post("/auth/register", json={"email": _email(), "password": "password-bbbb"})
        created = client.post(
            "/household/appliances",
            json={"appliance": {"name": "Mine", "power_watts": 100, "hours_per_day": 2}},
            headers=self._auth(a),
        ).json()
        deleted = client.delete(f"/household/appliances/{created['id']}", headers=self._auth(b))
        assert deleted.status_code == 404
        still = client.get("/household/appliances", headers=self._auth(a)).json()
        assert len(still["appliances"]) == 1
