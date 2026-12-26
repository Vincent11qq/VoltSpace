"""Flet: each appliance carries its voltage; appliances of another circuit voltage are refused.

The load check describes one circuit. Option A sends the nameplate voltage (110 V / 220 V)
with each appliance; the guard requested on top of it refuses an appliance whose voltage
differs from the circuit voltage set in Settings, with a prompt saying so.
"""

from __future__ import annotations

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
    {"key": "hair_dryer", "name_en": "Hair dryer", "name_zh": "吹風機",
     "power_watts": 1200, "hours_per_day": 0.3, "voltage": 110.0},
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
        self.dialogs = []

    def add(self, *controls):
        self.controls.extend(controls)

    def update(self):
        self.updates += 1

    def show_dialog(self, dialog):
        self.dialogs.append(dialog)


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


def find_chip(app, label):
    for node in walk(app.holder.content):
        if isinstance(node, ft.Container) and node.on_click is not None and label in texts(node):
            return node
    return None


@pytest.fixture()
def store(monkeypatch, tmp_path):
    def fake_request(path, *, method="GET", payload=None, timeout=25, token=None):
        if path == "/appliances/presets":
            return {"presets": PRESET_ROWS, "circuits": [],
                    "default_circuit_amps": 15, "default_voltage": 110}
        if path == "/tariffs":
            return {"plans": [{"id": "tw_residential_tiered", "name_en": "Residential tiered"}],
                    "default_plan_id": "tw_residential_tiered"}
        if path == "/household/appliances":
            return {"appliances": []}
        if path == "/product-recommendations":
            return {"recommendations": []}
        raise AssertionError(f"unexpected request {method} {path}")

    monkeypatch.setattr(app_module, "request", fake_request)
    monkeypatch.setattr(app_module, "PREFS_FILE", str(tmp_path / "prefs.json"))
    monkeypatch.setattr(app_module, "_persist_guest", lambda s: None)
    return app_module.Store(prefs_path=str(tmp_path / "prefs.json"))


def open_add_screen(store):
    app = app_module.App(FakePage(), store=store)
    app.go("form", mode="add")
    return app


class TestVoltageIsSent:
    def test_preset_voltage_comes_from_the_catalogue(self, store):
        assert app_module.PRESET_VOLTAGE["air_conditioner"] == 220.0
        assert app_module.PRESET_VOLTAGE["refrigerator"] == 110.0

    def test_to_api_includes_voltage_when_known(self):
        item = {"name": "AC", "watts": 900, "hours": 6, "days": 30, "voltage": 220}
        assert app_module.to_api(item)["voltage"] == 220.0

    def test_to_api_omits_an_unknown_voltage(self):
        item = {"name": "AC", "watts": 900, "hours": 6, "days": 30}
        assert "voltage" not in app_module.to_api(item)

    def test_reload_keeps_the_saved_voltage(self, monkeypatch, tmp_path):
        def fake_request(path, *, method="GET", payload=None, timeout=25, token=None):
            if path == "/appliances/presets":
                return {"presets": PRESET_ROWS, "circuits": [],
                        "default_circuit_amps": 15, "default_voltage": 110}
            if path == "/tariffs":
                return {"plans": [], "default_plan_id": "tw_residential_tiered"}
            if path == "/household/appliances":
                return {"appliances": [{"id": 1, "name": "Air conditioner",
                                        "power_watts": 900, "hours_per_day": 6,
                                        "days_per_month": 30, "voltage": 220.0}]}
            if path == "/household/dashboard":
                return {"bill": {"total_amount": 100.0, "season_label_en": "Summer"},
                        "consumption": {"total_monthly_kwh": 40.0,
                                        "appliances": [{"monthly_kwh": 40.0}]},
                        "summary": {"effective_rate_per_kwh": 2.5},
                        "recommendations": {"recommendations": []}}
            if path == "/calculate/load":
                return {"verdict": "no_limit", "total_power_watts": 0.0, "limit_watts": None}
            raise AssertionError(f"unexpected {path}")

        monkeypatch.setattr(app_module, "request", fake_request)
        monkeypatch.setattr(app_module, "PREFS_FILE", str(tmp_path / "p.json"))
        built = app_module.Store(prefs_path=str(tmp_path / "p.json"), token="test-token")
        assert built.st["appliances"][0]["voltage"] == 220.0


class TestVoltageGuard:
    def test_a_220v_appliance_is_refused_on_a_110v_circuit(self):
        message = app_module.voltage_mismatch(220, 110)
        assert message is not None
        assert "220 V" in message and "110 V" in message
        assert "can't be added" in message
        assert "Settings" in message

    def test_matching_voltages_pass(self):
        assert app_module.voltage_mismatch(110, 110) is None
        assert app_module.voltage_mismatch(None, 110) is None

    def test_quick_fill_puts_the_preset_voltage_in_the_form(self, store):
        app = open_add_screen(store)
        chip = find_chip(app, "Air conditioner")
        assert chip is not None, "quick-fill chip missing"
        chip.on_click(None)
        assert find_field(app, "Voltage (V)").value == "220"

    def test_saving_a_220v_preset_on_a_110v_circuit_is_refused(self, store):
        app = open_add_screen(store)
        find_chip(app, "Air conditioner").on_click(None)
        save = find_button(app, "Save")
        assert save is not None, "Save button missing"
        save.on_tap(None)

        assert store.st["appliances"] == [], "a 220 V appliance was added to a 110 V circuit"
        assert any("can't be added" in text for text in texts(app.holder.content)), \
            "the user was not told why"
        assert store.st["error"] is None

    def test_changing_the_field_to_the_circuit_voltage_allows_saving(self, store, monkeypatch):
        monkeypatch.setattr(store, "_recalculate", lambda: None)
        app = open_add_screen(store)
        find_chip(app, "Air conditioner").on_click(None)
        find_field(app, "Voltage (V)").value = "110"
        find_button(app, "Save").on_tap(None)

        assert len(store.st["appliances"]) == 1
        assert store.st["appliances"][0]["voltage"] == 110


class TestLoadSample:
    def test_only_presets_matching_the_circuit_voltage_are_loaded(self, store, monkeypatch):
        monkeypatch.setattr(store, "_recalculate", lambda: None)
        store.st["volts"] = 110.0
        store.load_sample()
        names = [item["name"] for item in store.st["appliances"]]
        assert "Air conditioner" not in names, "220 V air conditioner loaded on a 110 V circuit"
        assert "Refrigerator" in names
        assert all(item["voltage"] == 110.0 for item in store.st["appliances"])

    def test_a_220v_circuit_gets_the_air_conditioner(self, store, monkeypatch):
        monkeypatch.setattr(store, "_recalculate", lambda: None)
        store.st["volts"] = 220.0
        store.load_sample()
        names = [item["name"] for item in store.st["appliances"]]
        assert names == ["Air conditioner"]
        assert store.st["appliances"][0]["voltage"] == 220.0
