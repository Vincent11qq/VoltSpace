"""Flet: voltage belongs to the circuit; the form picks a circuit for each appliance.

Covers that the form has no free-voltage field, quick fill picks a matching circuit, saving a
preset whose voltage has no circuit is refused, an edited appliance cannot be moved to a
circuit of another voltage, and sample rows load onto a matching circuit.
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
]

ROOM = {"id": 1, "name": "Room", "amps": 15.0, "voltage": 110.0,
        "is_main": False, "max_watts": 1650.0}
AC_CIRCUIT = {"id": 2, "name": "AC", "amps": 15.0, "voltage": 220.0,
              "is_main": False, "max_watts": 3300.0}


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


def find_dropdown(app, label):
    for node in walk(app.holder.content):
        if isinstance(node, ft.Dropdown) and node.label == label:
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


def fake_backend(path, *, method="GET", payload=None, timeout=25, token=None):
    if path == "/appliances/presets":
        return {"presets": PRESET_ROWS, "circuits": [],
                "default_circuit_amps": 15, "default_voltage": 110}
    if path == "/tariffs":
        return {"plans": [{"id": "tw_residential_tiered", "name_en": "Residential tiered"}],
                "default_plan_id": "tw_residential_tiered"}
    if path == "/household/appliances":
        return {"appliances": []}
    if path == "/household/dashboard":
        return {"bill": {"total_amount": 100.0, "season_label_en": "Summer"},
                "consumption": {"total_monthly_kwh": 40.0,
                                "appliances": [{"monthly_kwh": 40.0}]},
                "summary": {"effective_rate_per_kwh": 2.5},
                "recommendations": {"recommendations": []}}
    if path == "/calculate/loads":
        return {"circuits": [], "whole_house": {
            "appliance_count": 0, "circuit_count": 0, "total_power_watts": 0.0,
            "unassigned_appliance_count": 0, "main": None}}
    if path == "/product-recommendations":
        return {"recommendations": []}
    raise AssertionError(f"unexpected request {method} {path}")


@pytest.fixture()
def store(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "request", fake_backend)
    monkeypatch.setattr(app_module, "PREFS_FILE", str(tmp_path / "prefs.json"))
    monkeypatch.setattr(app_module, "_persist_guest", lambda s: None)
    built = app_module.Store(prefs_path=str(tmp_path / "prefs.json"))
    built.st["circuits"] = [dict(ROOM), dict(AC_CIRCUIT)]
    return built


def open_add_screen(store):
    app = app_module.App(FakePage(), store=store)
    app.go("form", mode="add")
    return app


class TestVoltageIsSent:
    def test_preset_voltage_comes_from_the_catalogue(self, store):
        assert app_module.PRESET_VOLTAGE["air_conditioner"] == 220.0
        assert app_module.PRESET_VOLTAGE["refrigerator"] == 110.0

    def test_to_api_includes_voltage_and_circuit_id(self):
        item = {"name": "AC", "watts": 900, "hours": 6, "days": 30,
                "voltage": 220, "circuit_id": 2}
        payload = app_module.to_api(item)
        assert payload["voltage"] == 220.0
        assert payload["circuit_id"] == 2

    def test_to_api_omits_unknown_voltage_and_circuit(self):
        item = {"name": "AC", "watts": 900, "hours": 6, "days": 30}
        payload = app_module.to_api(item)
        assert "voltage" not in payload and "circuit_id" not in payload

    def test_reload_keeps_the_saved_voltage_and_circuit(self, monkeypatch, tmp_path):
        def fake_request(path, *, method="GET", payload=None, timeout=25, token=None):
            if path == "/appliances/presets":
                return {"presets": PRESET_ROWS, "circuits": [],
                        "default_circuit_amps": 15, "default_voltage": 110}
            if path == "/tariffs":
                return {"plans": [], "default_plan_id": "tw_residential_tiered"}
            if path == "/household/circuits":
                return {"count": 2, "circuits": [dict(ROOM), dict(AC_CIRCUIT)]}
            if path == "/household/appliances":
                return {"appliances": [{"id": 1, "name": "Air conditioner",
                                        "power_watts": 900, "hours_per_day": 6,
                                        "days_per_month": 30, "voltage": 220.0,
                                        "circuit_id": 2}]}
            if path == "/household/dashboard":
                return {"bill": {"total_amount": 100.0, "season_label_en": "Summer"},
                        "consumption": {"total_monthly_kwh": 40.0,
                                        "appliances": [{"monthly_kwh": 40.0}]},
                        "summary": {"effective_rate_per_kwh": 2.5},
                        "recommendations": {"recommendations": []}}
            if path == "/calculate/loads":
                return {"circuits": [], "whole_house": {
                    "appliance_count": 1, "circuit_count": 0, "total_power_watts": 900.0,
                    "unassigned_appliance_count": 1, "main": None}}
            raise AssertionError(f"unexpected {path}")

        monkeypatch.setattr(app_module, "request", fake_request)
        monkeypatch.setattr(app_module, "PREFS_FILE", str(tmp_path / "p.json"))
        built = app_module.Store(prefs_path=str(tmp_path / "p.json"), token="test-token")
        assert [c["id"] for c in built.st["circuits"]] == [1, 2]
        assert built.st["appliances"][0]["voltage"] == 220.0
        assert built.st["appliances"][0]["circuit_id"] == 2


class TestVoltageGuard:
    def test_a_220v_appliance_is_refused_on_a_110v_circuit(self):
        message = app_module.voltage_mismatch(220, 110)
        assert message is not None
        assert "220 V" in message and "110 V" in message
        assert "can't be added" in message
        assert "Circuits" in message

    def test_matching_voltages_pass(self):
        assert app_module.voltage_mismatch(110, 110) is None
        assert app_module.voltage_mismatch(None, 110) is None

    def test_quick_fill_picks_a_matching_circuit(self, store):
        app = open_add_screen(store)
        chip = find_chip(app, "Air conditioner")
        assert chip is not None, "quick-fill chip missing"
        chip.on_click(None)
        assert find_dropdown(app, "Circuit").value == "2", \
            "quick fill should select the 220 V circuit"

    def test_saving_a_220v_preset_without_a_220v_circuit_is_refused(self, store):
        store.st["circuits"] = [dict(ROOM)]
        app = open_add_screen(store)
        find_chip(app, "Air conditioner").on_click(None)
        find_button(app, "Save").on_tap(None)

        assert store.st["appliances"] == [], "a 220 V appliance was added to a 110 V circuit"
        assert any("can't be added" in text for text in texts(app.holder.content)), \
            "the user was not told why"
        assert store.st["error"] is None

    def test_choosing_a_matching_circuit_allows_saving(self, store, monkeypatch):
        monkeypatch.setattr(store, "_recalculate", lambda: None)
        app = open_add_screen(store)
        find_chip(app, "Air conditioner").on_click(None)

        find_dropdown(app, "Circuit").value = "1"
        find_button(app, "Save").on_tap(None)
        assert store.st["appliances"] == []
        assert any("can't be added" in text for text in texts(app.holder.content))

        find_dropdown(app, "Circuit").value = "2"
        find_button(app, "Save").on_tap(None)
        assert len(store.st["appliances"]) == 1
        added = store.st["appliances"][0]
        assert added["voltage"] == 220.0
        assert added["circuit_id"] == 2

    def test_editing_an_appliance_cannot_move_it_to_another_voltage(self, store, monkeypatch):
        monkeypatch.setattr(store, "_recalculate", lambda: None)
        store.st["appliances"] = [
            {"id": 1, "name": "Air conditioner", "icon": "air_conditioner", "watts": 900,
             "hours": 6, "days": 30, "voltage": 220.0, "circuit_id": 2,
             "on": True, "kwh": 0.0}
        ]
        app = app_module.App(FakePage(), store=store)
        app.go("form", mode="edit", id=1)
        assert find_dropdown(app, "Circuit").value == "2"

        find_dropdown(app, "Circuit").value = "1"
        find_button(app, "Save").on_tap(None)
        assert store.st["appliances"][0]["voltage"] == 220.0
        assert store.st["appliances"][0]["circuit_id"] == 2
        assert any("can't be added" in text for text in texts(app.holder.content))


class TestLoadSample:
    def test_only_presets_matching_the_circuit_voltage_are_loaded(self, store, monkeypatch):
        monkeypatch.setattr(store, "_recalculate", lambda: None)
        store.st["circuits"] = [dict(ROOM)]
        store.load_sample()
        names = [item["name"] for item in store.st["appliances"]]
        assert "Air conditioner" not in names, "220 V air conditioner loaded on a 110 V circuit"
        assert "Refrigerator" in names
        assert all(item["voltage"] == 110.0 for item in store.st["appliances"])
        assert all(item["circuit_id"] == 1 for item in store.st["appliances"])

    def test_a_220v_circuit_gets_the_air_conditioner(self, store, monkeypatch):
        monkeypatch.setattr(store, "_recalculate", lambda: None)
        store.st["circuits"] = [dict(AC_CIRCUIT)]
        store.load_sample()
        names = [item["name"] for item in store.st["appliances"]]
        assert names == ["Air conditioner"]
        assert store.st["appliances"][0]["voltage"] == 220.0
        assert store.st["appliances"][0]["circuit_id"] == 2
