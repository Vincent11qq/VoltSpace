"""The circuit voltage cannot be changed under existing appliances of another voltage.

Found hole: set the circuit to 220 V, add the 220 V air conditioner, then set the circuit back
to 110 V — the AC stayed, so the load check was mixing voltages again. Settings now refuses
that change; the breaker/voltage choice is also remembered per browser so a restart does not
silently reset a 220 V household to 110 V.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
FRONTEND = SERVER.parent / "frontend"
sys.path.insert(0, str(FRONTEND))

import flet as ft  # noqa: E402

import desktop.app as app_module  # noqa: E402

PRESET_ROWS = [
    {"key": "air_conditioner", "name_en": "Air conditioner", "name_zh": "冷氣機",
     "power_watts": 900, "hours_per_day": 6, "voltage": 220.0},
    {"key": "refrigerator", "name_en": "Refrigerator", "name_zh": "冰箱",
     "power_watts": 130, "hours_per_day": 24, "voltage": 110.0},
]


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

    def show_dialog(self, dialog):
        self.controls.append(dialog)

    def run_task(self, handler, *args, **kwargs):
        self.task = handler
        return None


class FakePrefs:
    def __init__(self, data=None):
        self.data = dict(data or {})

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value):
        self.data[key] = value
        return True


def walk(node):
    yield node
    for attribute in ("controls", "content", "label"):
        child = getattr(node, attribute, None)
        if isinstance(child, list):
            for item in child:
                yield from walk(item)
        elif child is not None and not isinstance(child, (str, int, float)):
            yield from walk(child)


def texts(node) -> list[str]:
    return [str(n.value) for n in walk(node) if isinstance(n, ft.Text) and n.value]


def find_field(app, label):
    for node in walk(app.holder.content):
        if isinstance(node, ft.TextField) and node.label == label:
            return node
    return None


def find_button(app, label):
    for node in walk(app.holder.content):
        if isinstance(node, ft.GestureDetector) and node.on_tap is not None:
            if label in texts(node):
                return node
    return None


@pytest.fixture()
def store(monkeypatch, tmp_path):
    def fake_request(path, *, method="GET", payload=None, timeout=25, token=None):
        if path == "/appliances/presets":
            return {"presets": PRESET_ROWS, "circuits": [],
                    "default_circuit_amps": 15, "default_voltage": 110}
        if path == "/tariffs":
            return {"plans": [], "default_plan_id": "tw_residential_tiered"}
        if path == "/household/appliances":
            return {"appliances": []}
        if path == "/household/dashboard":
            return {"bill": {"total_amount": 100.0, "season_label_en": "Summer"},
                    "consumption": {"total_monthly_kwh": 40.0,
                                    "appliances": [{"monthly_kwh": 40.0}]},
                    "summary": {"effective_rate_per_kwh": 2.5},
                    "recommendations": {"recommendations": []}}
        if path == "/calculate/load":
            return {"verdict": "no_limit", "total_power_watts": 0.0, "limit_watts": None}
        raise AssertionError(f"unexpected request {method} {path}")

    monkeypatch.setattr(app_module, "request", fake_request)
    monkeypatch.setattr(app_module, "PREFS_FILE", str(tmp_path / "prefs.json"))
    monkeypatch.setattr(app_module, "_persist_guest", lambda s: None)
    return app_module.Store(prefs_path=str(tmp_path / "prefs.json"))


def air_conditioner():
    return {"id": 1, "name": "Air conditioner", "icon": "air_conditioner", "watts": 900,
            "hours": 6, "days": 30, "voltage": 220.0, "on": True, "kwh": 0.0}


class TestSettingsVoltageGuard:
    def test_changing_to_110_with_a_220v_appliance_is_refused(self, store):
        store.st["appliances"] = [air_conditioner()]
        store.st["volts"] = 220.0
        app = app_module.App(FakePage(), store=store)
        app.go("settings")

        find_field(app, "Voltage (V)").value = "110"
        find_button(app, "Save settings").on_tap(None)

        assert store.st["volts"] == 220.0, "the circuit voltage was changed under a 220 V appliance"
        assert any("Can't change" in text for text in texts(app.holder.content)), \
            "the user was not told why"

    def test_changing_the_breaker_amps_alone_still_works(self, store):
        store.st["appliances"] = [air_conditioner()]
        store.st["volts"] = 220.0
        app = app_module.App(FakePage(), store=store)
        app.go("settings")

        find_field(app, "Breaker (A)").value = "20"
        find_button(app, "Save settings").on_tap(None)

        assert store.st["amps"] == 20.0
        assert store.st["volts"] == 220.0

    def test_changing_the_voltage_without_mismatched_appliances_is_allowed(self, store):
        store.st["volts"] = 110.0
        app = app_module.App(FakePage(), store=store)
        app.go("settings")

        find_field(app, "Voltage (V)").value = "220"
        find_button(app, "Save settings").on_tap(None)

        assert store.st["volts"] == 220.0
        assert any("Saved" in text for text in texts(app.holder.content))


class TestCircuitIsRemembered:
    def test_the_choice_is_written_to_the_browser(self, monkeypatch):
        class Page:
            def run_task(self, handler, *args, **kwargs):
                self.task = handler

        page = Page()
        prefs = FakePrefs()
        monkeypatch.setitem(app_module.CLIENT, "prefs", prefs)
        monkeypatch.setitem(app_module.CLIENT, "page", page)

        store = type("S", (), {"st": {"amps": 20.0, "volts": 220.0}})()
        app_module._persist_circuit(store)
        asyncio.run(page.task())

        saved = json.loads(prefs.data[app_module.CIRCUIT_KEY])
        assert saved == {"amps": 20.0, "volts": 220.0}

    def test_a_saved_circuit_is_restored_before_the_household(self, monkeypatch):
        prefs = FakePrefs({app_module.CIRCUIT_KEY: json.dumps({"amps": 20.0, "volts": 220.0})})
        monkeypatch.setitem(app_module.CLIENT, "prefs", prefs)

        calls = []

        class Store:
            token = ""
            st = {"amps": 15.0, "volts": 110.0, "appliances": []}

            def reload(self):
                calls.append("reload")

        class FakeApp:
            store = Store()

            def rebuild(self):
                calls.append("rebuild")

        asyncio.run(app_module._restore_session(FakeApp()))
        assert FakeApp.store.st["amps"] == 20.0
        assert FakeApp.store.st["volts"] == 220.0
        assert "reload" in calls
