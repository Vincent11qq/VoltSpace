"""Flet sessions: the login token must not leak between visitors of the hosted page.

Previously the token was written into desktop_prefs.json (a file on the server) and held in
a module-global dict, so every visitor of voltspace-flet appeared logged in as the last
person who tested. Now the token lives on each Store (per page) and is remembered in the
browser's own SharedPreferences.
"""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
FRONTEND = SERVER.parent / "frontend"
sys.path.insert(0, str(FRONTEND))

import desktop.app as app_module  # noqa: E402


class FakePrefs:
    def __init__(self, data=None):
        self.data = dict(data or {})
        self.removed = []

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value):
        self.data[key] = value
        return True

    async def remove(self, key):
        self.removed.append(key)
        self.data.pop(key, None)
        return True


class TestNoServerSideToken:
    def test_a_token_in_the_shared_prefs_file_is_ignored_and_removed(self, monkeypatch, tmp_path):
        """The old build wrote auth_token into desktop_prefs.json (shared by all visitors)."""

        prefs_file = tmp_path / "desktop_prefs.json"
        prefs_file.write_text('{"auth_token": "leaked-token"}', encoding="utf-8")

        calls = []

        def fake_request(path, **kwargs):
            calls.append(path)
            if path == "/appliances/presets":
                return {"presets": [], "circuits": [], "default_circuit_amps": 15,
                        "default_voltage": 110}
            if path == "/tariffs":
                return {"plans": [], "default_plan_id": "x"}
            raise AssertionError(f"unexpected {path}")

        monkeypatch.setattr(app_module, "request", fake_request)
        store = app_module.Store(prefs_path=str(prefs_file))

        assert store.token == "", "a token from the server-side prefs must not sign anyone in"
        assert "/household/appliances" not in calls
        saved = io.open(prefs_file, encoding="utf-8").read()
        assert "auth_token" not in saved, "the legacy token should be deleted from the file"

    def test_two_stores_do_not_share_a_token(self, monkeypatch, tmp_path):
        def fake_request(path, **kwargs):
            if path in ("/appliances/presets", "/tariffs"):
                return {}
            raise AssertionError(f"unexpected {path}")

        monkeypatch.setattr(app_module, "request", fake_request)
        first = app_module.Store(prefs_path=str(tmp_path / "a.json"))
        second = app_module.Store(prefs_path=str(tmp_path / "b.json"))
        first.token = "alice"
        assert second.token == ""

    def test_store_token_does_not_write_the_server_prefs(self, monkeypatch, tmp_path):
        monkeypatch.setattr(app_module, "_persist_token", lambda store: None)

        def fake_request(path, **kwargs):
            return {}

        monkeypatch.setattr(app_module, "request", fake_request)
        store = app_module.Store(prefs_path=str(tmp_path / "p.json"))
        store.store_token("secret-token")
        assert store.token == "secret-token"
        assert "auth_token" not in store.prefs


class TestClientSideRestore:
    def test_restore_session_reads_the_browser_token(self, monkeypatch):
        prefs = FakePrefs({app_module.TOKEN_KEY: "browser-token"})
        monkeypatch.setitem(app_module.CLIENT, "prefs", prefs)

        calls = []

        class Store:
            token = ""
            st = {"appliances": []}

            def reload(self):
                calls.append("reload")

            def _recalculate(self):
                pass

        class FakeApp:
            store = Store()

            def rebuild(self):
                calls.append("rebuild")

        asyncio.run(app_module._restore_session(FakeApp()))
        assert FakeApp.store.token == "browser-token"
        assert "reload" in calls

    def test_no_token_leaves_the_store_signed_out(self, monkeypatch):
        monkeypatch.setitem(app_module.CLIENT, "prefs", FakePrefs({}))

        class Store:
            token = ""
            st = {"appliances": []}

            def reload(self):
                raise AssertionError("must not reload without a token")

        class FakeApp:
            store = Store()

            def rebuild(self):
                pass

        asyncio.run(app_module._restore_session(FakeApp()))
        assert FakeApp.store.token == ""

    def test_logout_clears_the_browser_token(self, monkeypatch):
        prefs = FakePrefs({app_module.TOKEN_KEY: "browser-token"})

        class Page:
            def run_task(self, handler, *args, **kwargs):
                self.task = handler

        page = Page()
        monkeypatch.setitem(app_module.CLIENT, "prefs", prefs)
        monkeypatch.setitem(app_module.CLIENT, "page", page)

        stored = []
        monkeypatch.setattr(app_module, "_persist_token", lambda store: stored.append(store.token))
        monkeypatch.setattr(app_module, "_load_guest", _noop_async)

        class Store:
            token = "browser-token"
            st = {"appliances": [{"name": "AC"}]}

            def store_token(self, token):
                self.token = token or ""
                app_module._persist_token(self)

            def reload(self):
                pass

        class FakeApp:
            store = Store()
            history = type("H", (), {"clear": staticmethod(lambda: None)})()

            def go(self, name):
                self.screen = name

        app = FakeApp()
        app_module._logout(app)
        assert app.store.token == ""
        assert stored == [""]
        assert app.screen == "home"


async def _noop_async(*args, **kwargs):
    return None
