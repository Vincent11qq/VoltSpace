"""Accounts: register / login, password hashing, signed session tokens.

Design notes
------------
* Passwords are stored as PBKDF2-HMAC-SHA256 with a per-account random salt and 210,000
  iterations; never in clear text, never logged.
* Sessions are stateless: a token is ``base64(payload).base64(hmac_sha256)`` with an expiry.
  Logging out is the client dropping the token. The signing secret comes from
  ``VOLTSPACE_SECRET_KEY``; if unset one is generated once and kept in the data directory,
  so restarting the server does not log everybody out.
* An account owns one household: ``household_id`` (a uuid) is what the appliance store is
  scoped by, so two accounts never see each other's appliances.
* Storage mirrors the appliance store: Supabase when it is configured, SQLite otherwise.
  That keeps accounts alive across Render restarts (the container filesystem is ephemeral).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .storage import supabase_settings
from .store import StoreError, default_path

PBKDF2_ITERATIONS = 210_000
TOKEN_TTL_SECONDS = 30 * 24 * 3600
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 8


class AuthError(Exception):
    """A registration or login problem, phrased for the person reading the screen."""

    def __init__(self, message: str, *, code: str = "auth_error", field: str | None = None):
        super().__init__(message)
        self.code = code
        self.field = field


# ------------------------------------------------------------------ passwords
def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    """Return ``(salt_hex, hash_hex)`` for a password."""

    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return salt.hex(), digest.hex()


def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    _, digest = hash_password(password, salt)
    return hmac.compare_digest(digest, hash_hex)


# ------------------------------------------------------------------ tokens
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _secret() -> bytes:
    configured = (os.environ.get("VOLTSPACE_SECRET_KEY") or "").strip()
    if configured:
        return configured.encode("utf-8")
    path = Path(default_path()).parent / "secret.key"
    try:
        if path.exists():
            return path.read_bytes()
        secret = secrets.token_bytes(32)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(secret)
        return secret
    except OSError:
        # Read-only filesystem: fall back to a per-process secret (sessions end on restart).
        return _FALLBACK_SECRET


_FALLBACK_SECRET = secrets.token_bytes(32)


def create_token(account_id: int, *, ttl: int = TOKEN_TTL_SECONDS, now: float | None = None) -> str:
    payload = {"sub": account_id, "exp": int((now or time.time()) + ttl)}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = _b64(hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{signature}"


def read_token(token: str) -> int | None:
    """Return the account id for a valid, unexpired token, else ``None``."""

    try:
        body, signature = token.split(".", 1)
    except ValueError:
        return None
    expected = _b64(hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        payload = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or int(payload.get("exp", 0)) < time.time():
        return None
    try:
        return int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        return None


# ------------------------------------------------------------------ validation
def validate_credentials(email: Any, password: Any) -> tuple[str, str]:
    if not isinstance(email, str) or not EMAIL_PATTERN.match(email.strip()):
        raise AuthError("Please enter a valid email address.", code="invalid_email", field="email")
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters.",
            code="invalid_password",
            field="password",
        )
    return email.strip().lower(), password


def public_account(account: dict[str, Any]) -> dict[str, Any]:
    """What the API is allowed to return about an account."""

    return {
        "id": account["id"],
        "email": account["email"],
        "name": account.get("name") or "",
        "household_id": account["household_id"],
    }


# ------------------------------------------------------------------ SQLite store
class SqliteAccountStore:
    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS accounts (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        email         TEXT NOT NULL UNIQUE,
        name          TEXT NOT NULL DEFAULT '',
        password_salt TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        household_id  TEXT NOT NULL UNIQUE,
        created_at    TEXT NOT NULL DEFAULT (datetime('now'))
    );
    """

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else default_path()
        self._lock = threading.Lock()

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.executescript(self._SCHEMA)
        return connection

    def get(self, account_id: int) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        return dict(row) if row else None

    def get_by_email(self, email: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM accounts WHERE email = ?", (email,)).fetchone()
        return dict(row) if row else None

    def create(self, email: str, name: str, salt: str, digest: str) -> dict[str, Any]:
        household = str(uuid.uuid4())
        with self._lock, self._connect() as connection:
            try:
                cursor = connection.execute(
                    "INSERT INTO accounts (email, name, password_salt, password_hash, household_id) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (email, name, salt, digest, household),
                )
            except sqlite3.IntegrityError as exc:
                raise AuthError(
                    "An account with this email already exists.", code="email_taken", field="email"
                ) from exc
            row = connection.execute(
                "SELECT * FROM accounts WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        return dict(row)


# ------------------------------------------------------------------ Supabase store
class SupabaseAccountStore:
    """Same interface over PostgREST, so accounts survive a container restart."""

    def __init__(self, settings: dict[str, Any]) -> None:
        self.base = f"{settings['url'].rstrip('/')}/rest/v1"
        self.key = settings["key"]

    def _headers(self, prefer: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": self.key,
            "Authorization": f"Bearer {self.key}",
            "Accept": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _client(self):
        import httpx

        client = getattr(self, "_http", None)
        if client is None:
            client = httpx.Client(timeout=6.0)
            self._http = client
        return client

    def _request(self, method: str, *, params=None, body=None) -> Any:
        import httpx

        try:
            if True:
                client = self._client()
                response = client.request(
                    method,
                    f"{self.base}/accounts",
                    params=params or [],
                    json=body,
                    headers={**self._headers("return=representation"), "Content-Type": "application/json"},
                )
                response.raise_for_status()
                return response.json() if response.content else None
        except httpx.HTTPError as exc:
            raise StoreError(f"accounts table unavailable: {exc}") from exc

    def get(self, account_id: int) -> dict[str, Any] | None:
        rows = self._request("GET", params=[("id", f"eq.{account_id}"), ("limit", "1")])
        return rows[0] if rows else None

    def get_by_email(self, email: str) -> dict[str, Any] | None:
        rows = self._request("GET", params=[("email", f"eq.{email}"), ("limit", "1")])
        return rows[0] if rows else None

    def create(self, email: str, name: str, salt: str, digest: str) -> dict[str, Any]:
        try:
            rows = self._request(
                "POST",
                body={
                    "email": email,
                    "name": name,
                    "password_salt": salt,
                    "password_hash": digest,
                    "household_id": str(uuid.uuid4()),
                },
            )
        except StoreError as exc:
            if "duplicate" in str(exc).lower() or "23505" in str(exc):
                raise AuthError(
                    "An account with this email already exists.", code="email_taken", field="email"
                ) from exc
            raise
        return rows[0] if isinstance(rows, list) else rows


def create_account_store() -> Any:
    """Supabase when it is reachable, otherwise the local SQLite file.

    Mirrors the appliance store's "auto" behaviour: a configured-but-dead Supabase must not
    make login impossible. The probe is one cheap SELECT; any failure falls back.
    """

    try:
        settings = supabase_settings()
    except Exception as exc:
        print(f"[voltspace] account store: Supabase misconfigured, using local SQLite: {exc}")
        return SqliteAccountStore()

    if settings:
        store = SupabaseAccountStore(settings)
        try:
            store._request("GET", params=[("select", "id"), ("limit", "1")])
            return store
        except Exception as exc:
            print(
                "[voltspace] account store: Supabase accounts table unavailable "
                f"({exc}); using local SQLite instead"
            )
            return SqliteAccountStore()

    return SqliteAccountStore()


# ------------------------------------------------------------------ service layer
def register(store: Any, email: Any, password: Any, name: Any = "") -> tuple[dict[str, Any], str]:
    clean_email, clean_password = validate_credentials(email, password)
    if store.get_by_email(clean_email):
        raise AuthError("An account with this email already exists.", code="email_taken", field="email")
    salt, digest = hash_password(clean_password)
    account = store.create(clean_email, str(name or "").strip()[:60], salt, digest)
    return account, create_token(int(account["id"]))


def login(store: Any, email: Any, password: Any) -> tuple[dict[str, Any], str]:
    if not isinstance(email, str) or not isinstance(password, str):
        raise AuthError("Please enter your email and password.", code="invalid_credentials")
    account = store.get_by_email(email.strip().lower())
    if not account or not verify_password(password, account["password_salt"], account["password_hash"]):
        raise AuthError("Email or password is incorrect.", code="invalid_credentials")
    return account, create_token(int(account["id"]))
