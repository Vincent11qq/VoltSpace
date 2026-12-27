"""Guest mode: data stays in the browser, never in the shared server household."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
FRONTEND = SERVER.parent / "frontend"
sys.path.insert(0, str(FRONTEND))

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


class FakePrefs:
    def __init__(self, store=None):
        self.data = dict(store or {})

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value):
        self.data[key] = value
        return True


@pytest.fixture()
def signed_out(monkeypatch):
    monkeypatch.setattr(app_module, "_persist_guest", lambda store: None)


class TestFletGuestSaves:
    def test_saving_as_a_guest_does_not_touch_the_household_endpoint(self, monkeypatch, signed_out):
        calls = []

        def fake_request(path, **kwargs):
            calls.append(path)
            if path == "/appliances/presets":
                return {"presets": [], "circuits": [], "default_circuit_amps": 15,
                        "default_voltage": 110}
            if path == "/tariffs":
                return {"plans": [], "default_plan_id": "x"}
            # Guest save recalculates through the stateless calculator endpoints.
            if path == "/household/dashboard":
                return {"bill": {"total_amount": 100.0, "season_label_en": "Summer"},
                        "consumption": {"total_monthly_kwh": 40.0,
                                        "appliances": [{"monthly_kwh": 40.0}]},
                        "summary": {"effective_rate_per_kwh": 2.5},
                        "recommendations": {"recommendations": []}}
            if path == "/calculate/loads":
                return {
                    "circuits": [
                        {"circuit_id": 1, "name": "Room", "amps": 15, "voltage": 110,
                         "is_main": False, "appliance_count": 1,
                         "total_power_watts": 900.0, "limit_watts": 1650.0,
                         "usage_percent_of_limit": 54.55, "verdict": "near_limit",
                         "severity": "warning"},
                    ],
                    "whole_house": {
                        "appliance_count": 1, "circuit_count": 1,
                        "total_power_watts": 900.0,
                        "unassigned_appliance_count": 0, "main": None,
                    },
                }
            raise AssertionError(f"unexpected {path}")

        monkeypatch.setattr(app_module, "request", fake_request)
        monkeypatch.setattr(app_module, "PREFS_FILE", str(SERVER / ".test-data" / "prefs_guest.json"))
        store = app_module.Store(prefs_path=str(SERVER / ".test-data" / "prefs_guest.json"))
        store.st["appliances"] = [
            {"id": 1, "name": "AC", "icon": "air_conditioner", "watts": 900, "hours": 6,
             "days": 30, "on": True, "kwh": 0.0}
        ]

        assert store.save() is True
        assert "/household/appliances" not in calls

    def test_the_guest_write_goes_to_client_storage(self, monkeypatch):
        captured = {}

        class Page:
            def run_task(self, handler, *args, **kwargs):
                captured["task"] = handler
                return None

        prefs = FakePrefs()
        monkeypatch.setitem(app_module.CLIENT, "prefs", prefs)
        monkeypatch.setitem(app_module.CLIENT, "page", Page())

        class Store:
            st = {"appliances": [{"id": 1, "name": "AC", "watts": 900, "hours": 6,
                                  "days": 30, "on": True, "kwh": 3.0}]}

        app_module._persist_guest(Store())
        assert "task" in captured, "a write task should have been scheduled"
        asyncio.run(captured["task"]())
        assert app_module.GUEST_KEY in prefs.data
        assert "AC" in prefs.data[app_module.GUEST_KEY]
        assert "kwh" not in prefs.data[app_module.GUEST_KEY]  # derived value is not stored


class TestFletGuestLoad:
    def test_the_guest_list_is_restored_from_client_storage(self, monkeypatch, signed_out):
        import json

        prefs = FakePrefs({
            app_module.GUEST_KEY: json.dumps([
                {"id": 1, "name": "Fan", "icon": "electric_fan", "watts": 50,
                 "hours": 8, "days": 30, "on": True}
            ])
        })
        monkeypatch.setitem(app_module.CLIENT, "prefs", prefs)

        calls = []

        class Store:
            token = ""
            st = {"appliances": [], "load": {}}

            def _recalculate(self):
                calls.append("recalc")

            def reload(self):
                pass

        class FakeApp:
            store = Store()

            def rebuild(self):
                calls.append("rebuild")

        asyncio.run(app_module._load_guest(FakeApp()))
        assert FakeApp.store.st["appliances"][0]["name"] == "Fan"
        assert "recalc" in calls and "rebuild" in calls

    def test_a_signed_in_user_is_not_overwritten_by_the_guest_list(self, monkeypatch):
        monkeypatch.setitem(app_module.CLIENT, "prefs", FakePrefs({app_module.GUEST_KEY: "[]"}))

        class FakeApp:
            store = type("S", (), {"st": {"appliances": [{"name": "Server"}]},
                                   "token": "token"})()

        asyncio.run(app_module._load_guest(FakeApp()))
        assert FakeApp.store.st["appliances"] == [{"name": "Server"}]


class TestWebGuestMode:
    def test_the_web_client_stores_guests_in_localstorage(self):
        source = (FRONTEND / "web" / "app.js").read_text(encoding="utf-8")
        assert "voltspace.guest.v1" in source
        assert "function readGuestItems" in source
        assert "function writeGuestItems" in source

    def test_guest_load_and_save_branch_on_the_token(self):
        source = (FRONTEND / "web" / "app.js").read_text(encoding="utf-8")
        # loadSaved and saveAll both start with the signed-out check
        assert source.count("if (!authToken) {") >= 3, "guest branches missing"
