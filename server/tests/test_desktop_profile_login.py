"""Flet behaviour: signed-out Home is empty, Profile opens login, login loads the account."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
FRONTEND = SERVER.parent / "frontend"
sys.path.insert(0, str(FRONTEND))

import flet as ft  # noqa: E402

import desktop.app as app_module  # noqa: E402


class FakePage:
    width = 390
    height = 700

    def __init__(self):
        self.title = self.bgcolor = self.padding = self.fonts = self.theme_mode = None
        self.horizontal_alignment = self.vertical_alignment = None
        self.window = type("W", (), {"width": None, "height": None})()
        self.on_resized = None
        self.controls = []
        self.updates = 0

    def add(self, *controls):
        self.controls.extend(controls)

    def update(self):
        self.updates += 1


class StubStore:
    def __init__(self, *args, **kwargs):
        self.token = kwargs.get("token", "")
        self.st = app_module.default_state()
        self.st["appliances"] = []
        self.st["amps"] = 15.0
        self.st["volts"] = 110.0
        self.prefs = {}

    def reload(self):
        return None

    def remember(self, *args, **kwargs):
        return None

    def save(self):
        return None

    def load_token(self):
        return False

    def has_account(self):
        return False

    def store_token(self, token):
        self.token = token or ""


@pytest.fixture()
def no_token(monkeypatch):
    # Stores start signed out unless constructed with token=...
    return None


class TestSignedOut:
    def test_reload_does_not_read_a_household_when_signed_out(self, monkeypatch, no_token
    ):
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
        monkeypatch.setattr(app_module, "PREFS_FILE", str(SERVER / ".test-data" / "prefs_profile.json"))
        store = app_module.Store(prefs_path=str(SERVER / ".test-data" / "prefs_profile.json"))

        assert "/household/appliances" not in calls, "a signed-out user must not read the shared household"
        assert store.st["appliances"] == []

    def test_profile_opens_login_when_signed_out(self, monkeypatch, no_token):
        monkeypatch.setattr(app_module, "Store", StubStore)
        app = app_module.App(FakePage(), store=StubStore())
        app.go("home")
        profile = _find_profile(app.holder.content)
        assert profile is not None, "Profile button missing from the header"
        assert profile.on_click is not None, "Profile button has no action"
        profile.on_click(None)
        assert app.current[0] == "login"


class TestSignedIn:
    def test_profile_opens_settings_when_signed_in(self, monkeypatch):
        monkeypatch.setattr(app_module, "Store", StubStore)
        app = app_module.App(FakePage(), store=StubStore(token="test-token"))
        app.go("home")
        profile = _find_profile(app.holder.content)
        profile.on_click(None)
        assert app.current[0] == "settings"

    def test_reload_reads_the_household_when_signed_in(self, monkeypatch):
        calls = []

        def fake_request(path, **kwargs):
            calls.append(path)
            if path == "/appliances/presets":
                return {"presets": [], "circuits": [], "default_circuit_amps": 15,
                        "default_voltage": 110}
            if path == "/tariffs":
                return {"plans": [], "default_plan_id": "x"}
            if path == "/household/circuits":
                return {"count": 1, "circuits": [
                    {"id": 1, "name": "Room", "amps": 15, "voltage": 110,
                     "is_main": False, "max_watts": 1650},
                ]}
            if path == "/household/appliances":
                return {"appliances": [{"id": 1, "name": "My AC", "power_watts": 900,
                                        "hours_per_day": 6, "days_per_month": 30,
                                        "circuit_id": 1}]}
            if path == "/product-recommendations":
                return {"recommendations": []}
            if path == "/household/dashboard":
                return {
                    "bill": {"total_amount": 100.0, "season_label_en": "Summer"},
                    "consumption": {"total_monthly_kwh": 40.0,
                                    "appliances": [{"monthly_kwh": 40.0}]},
                    "summary": {"effective_rate_per_kwh": 2.5},
                    "recommendations": {"recommendations": []},
                }
            if path == "/calculate/loads":
                return {"circuits": [], "whole_house": {
                    "appliance_count": 1, "circuit_count": 0, "total_power_watts": 900.0,
                    "unassigned_appliance_count": 1, "main": None}}
            raise AssertionError(f"unexpected {path}")

        monkeypatch.setattr(app_module, "request", fake_request)
        store = app_module.Store(
            prefs_path=str(SERVER / ".test-data" / "prefs_profile2.json"), token="test-token"
        )

        assert "/household/appliances" in calls
        assert [a["name"] for a in store.st["appliances"]] == ["My AC"]


def _find_profile(node):
    """The header Profile container: a Column whose second child is the text 'Profile'."""

    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, ft.Container) and current.on_click is not None:
            inner = current.content
            if isinstance(inner, ft.Column):
                texts = [c for c in inner.controls if isinstance(c, ft.Text)]
                if texts and texts[0].value == "Profile":
                    return current
        for attribute in ("controls", "content"):
            child = getattr(current, attribute, None)
            if isinstance(child, list):
                stack.extend(child)
            elif child is not None and not isinstance(child, (str, int, float)):
                stack.append(child)
    return None
