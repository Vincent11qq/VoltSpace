"""Dead Supabase must not block registration: the account store falls back to SQLite."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from app import accounts  # noqa: E402


@pytest.fixture()
def dead_supabase(monkeypatch):
    """Supabase settings pointing at a host that cannot resolve."""

    monkeypatch.setattr(
        accounts,
        "supabase_settings",
        lambda: {"url": "https://no-such-project.invalid", "key": "service-key",
                 "table": "appliances", "household_id": None},
    )


class TestFallback:
    def test_unreachable_supabase_falls_back_to_sqlite(self, dead_supabase, tmp_path, monkeypatch):
        monkeypatch.setenv("VOLTSPACE_DB", str(tmp_path / "fallback.db"))
        store = accounts.create_account_store()
        assert isinstance(store, accounts.SqliteAccountStore)

        # and the fallback actually works
        account, token = accounts.register(store, "fb@example.com", "password-123")
        assert account["email"] == "fb@example.com"
        assert accounts.read_token(token) == account["id"]

    def test_sqlite_when_no_supabase_is_configured(self, monkeypatch, tmp_path):
        monkeypatch.setattr(accounts, "supabase_settings", lambda: None)
        monkeypatch.setenv("VOLTSPACE_DB", str(tmp_path / "plain.db"))
        assert isinstance(accounts.create_account_store(), accounts.SqliteAccountStore)

    def test_a_working_supabase_is_still_used(self, monkeypatch):
        class FakeSupabase:
            used = False

            def __init__(self, settings):
                self.settings = settings

            def _request(self, method, **kwargs):
                FakeSupabase.used = True
                return []

        monkeypatch.setattr(accounts, "supabase_settings", lambda: {"url": "https://ok.example", "key": "k"})
        monkeypatch.setattr(accounts, "SupabaseAccountStore", FakeSupabase)
        assert isinstance(accounts.create_account_store(), FakeSupabase)
        assert FakeSupabase.used, "a reachable Supabase should win over SQLite"
