"""Flet: user-defined circuits (add / edit / main switch / delete) and guest persistence.

Circuits replaced the old Settings -> Breaker / Voltage pair. A circuit's voltage cannot be
changed while appliances are still on it, a circuit in use cannot be deleted or turned into
the main switch, amp-only edits always work, and old guest items are migrated by voltage.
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


def find_switch(app):
    for node in walk(app.holder.content):
        if isinstance(node, ft.Switch):
            return node
    return None


def find_clickable(app, label):
    """The circuit row (a clickable container) whose text contains ``label``."""

    for node in walk(app.holder.content):
        if isinstance(node, ft.Container) and node.on_click is not None and label in texts(node):
            return node
    return None


def fake_backend(path, *, method="GET", payload=None, timeout=25, token=None):
    if path == "/appliances/presets":
        return {"presets": PRESET_ROWS, "circuits": [],
                "default_circuit_amps": 15, "default_voltage": 110}
    if path == "/tariffs":
        return {"plans": [], "default_plan_id": "tw_residential_tiered"}
    if path == "/household/dashboard":
        return {"bill": {"total_amount": 100.0, "season_label_en": "Summer"},
                "consumption": {"total_monthly_kwh": 40.0,
                                "appliances": [{"monthly_kwh": 40.0}]},
                "summary": {"effective_rate_per_kwh": 2.5},
                "recommendations": {"recommendations": []}}
    if path == "/calculate/loads":
        return {"circuits": [
            {"circuit_id": 1, "name": "Room", "amps": 15.0, "voltage": 110.0,
             "is_main": False, "appliance_count": 0, "total_power_watts": 0.0,
             "limit_watts": 1650.0, "usage_percent_of_limit": 0.0,
             "verdict": "safe", "severity": "ok"},
        ], "whole_house": {
            "appliance_count": 0, "circuit_count": 1, "total_power_watts": 0.0,
            "unassigned_appliance_count": 0, "main": None}}
    if path == "/product-recommendations":
        return {"recommendations": []}
    if path == "/household/appliances":
        return {"appliances": []}
    raise AssertionError(f"unexpected request {method} {path}")


@pytest.fixture()
def store(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "request", fake_backend)
    monkeypatch.setattr(app_module, "PREFS_FILE", str(tmp_path / "prefs.json"))
    monkeypatch.setattr(app_module, "_persist_guest", lambda s: None)
    monkeypatch.setitem(app_module.CLIENT, "prefs", None)
    monkeypatch.setitem(app_module.CLIENT, "page", None)
    built = app_module.Store(prefs_path=str(tmp_path / "prefs.json"))
    built.st["circuits"] = [dict(ROOM), dict(AC_CIRCUIT)]
    return built


def open_circuits(store):
    app = app_module.App(FakePage(), store=store)
    app.go("circuits")
    return app


def fan_on_room():
    return {"id": 1, "name": "Fan", "icon": "electric_fan", "watts": 50, "hours": 8,
            "days": 30, "voltage": 110.0, "circuit_id": 1, "on": True, "kwh": 0.0}


class TestCircuitScreen:
    def test_the_circuits_button_is_on_settings_and_the_old_fields_are_gone(self, store):
        app = app_module.App(FakePage(), store=store)
        app.go("settings")
        assert find_field(app, "Voltage (V)") is None
        assert find_field(app, "Breaker (A)") is None
        assert find_button(app, "Circuits") is not None

    def test_the_screen_lists_the_circuits(self, store):
        app = open_circuits(store)
        body = texts(app.holder.content)
        assert any("Room" in text for text in body)
        assert any("AC" in text for text in body)
        assert "Whole house:" in " ".join(body)

    def test_changing_the_voltage_with_an_appliance_on_it_is_refused(self, store):
        store.st["appliances"] = [fan_on_room()]
        app = open_circuits(store)
        find_clickable(app, "Room").on_click(None)
        assert find_field(app, "Circuit name").value == "Room"

        find_field(app, "Voltage (V)").value = "220"
        find_button(app, "Save circuit").on_tap(None)

        assert store.st["circuits"][0]["voltage"] == 110.0
        assert any("voltage cannot change" in text for text in texts(app.holder.content)), \
            "the user was not told why"

    def test_changing_the_breaker_amps_alone_still_works(self, store, monkeypatch):
        store.st["appliances"] = [fan_on_room()]
        app = open_circuits(store)
        find_clickable(app, "Room").on_click(None)
        find_field(app, "Breaker (A)").value = "20"
        find_button(app, "Save circuit").on_tap(None)

        assert store.st["circuits"][0]["amps"] == 20.0
        assert store.st["circuits"][0]["voltage"] == 110.0

    def test_a_circuit_with_appliances_cannot_become_the_main_switch(self, store):
        store.st["appliances"] = [fan_on_room()]
        app = open_circuits(store)
        find_clickable(app, "Room").on_click(None)
        find_switch(app).value = True
        find_button(app, "Save circuit").on_tap(None)

        assert not store.st["circuits"][0]["is_main"]
        assert any("cannot become the main switch" in text for text in texts(app.holder.content))

    def test_adding_a_circuit(self, store):
        app = open_circuits(store)
        find_field(app, "Circuit name").value = "Kitchen"
        find_field(app, "Breaker (A)").value = "20"
        find_field(app, "Voltage (V)").value = "220"
        find_button(app, "Save circuit").on_tap(None)

        added = [c for c in store.st["circuits"] if c["name"] == "Kitchen"]
        assert len(added) == 1
        assert added[0]["amps"] == 20.0 and added[0]["voltage"] == 220.0
        assert any("Kitchen" in text for text in texts(app.holder.content))

    def test_only_one_main_switch_exists(self, store):
        app = open_circuits(store)
        find_field(app, "Circuit name").value = "Main A"
        find_field(app, "Breaker (A)").value = "50"
        find_switch(app).value = True
        find_button(app, "Save circuit").on_tap(None)
        first = next(c for c in store.st["circuits"] if c.get("is_main"))
        assert first["name"] == "Main A"

        # Add new -> another main switch
        find_field(app, "Circuit name").value = "Main B"
        find_field(app, "Breaker (A)").value = "60"
        find_switch(app).value = True
        find_button(app, "Save circuit").on_tap(None)

        mains = [c for c in store.st["circuits"] if c.get("is_main")]
        assert [c["name"] for c in mains] == ["Main B"]

    def test_a_circuit_used_by_an_appliance_cannot_be_deleted(self, store):
        store.st["appliances"] = [fan_on_room()]
        app = open_circuits(store)
        find_clickable(app, "Room").on_click(None)
        find_button(app, "Delete selected circuit").on_tap(None)

        assert any(c["id"] == 1 for c in store.st["circuits"])
        assert any("still on this circuit" in text for text in texts(app.holder.content))

    def test_an_unused_circuit_can_be_deleted(self, store):
        app = open_circuits(store)
        find_clickable(app, "Room").on_click(None)
        find_button(app, "Delete selected circuit").on_tap(None)
        assert [c["name"] for c in store.st["circuits"]] == ["AC"]


class TestGuestCircuits:
    def test_guest_circuits_are_written_to_the_browser(self, monkeypatch):
        class Page:
            def run_task(self, handler, *args, **kwargs):
                self.task = handler

        page = Page()
        prefs = FakePrefs()
        monkeypatch.setitem(app_module.CLIENT, "prefs", prefs)
        monkeypatch.setitem(app_module.CLIENT, "page", page)
        stub = type("S", (), {"st": {"appliances": [], "circuits": [dict(ROOM)]}})()

        app_module._persist_guest_circuits(stub)
        asyncio.run(page.task())

        saved = json.loads(prefs.data[app_module.GUEST_CIRCUITS_KEY])
        assert saved[0]["name"] == "Room"

    def test_old_guest_items_get_default_circuits_per_voltage(self):
        items = [
            {"id": 1, "name": "AC", "voltage": 220.0},
            {"id": 2, "name": "PC", "voltage": 110.0},
        ]
        items, circuits = app_module.ensure_guest_circuits(items, [])
        assert sorted(c["voltage"] for c in circuits) == [110.0, 220.0]
        assert all(c["amps"] == 15.0 and not c["is_main"] for c in circuits)
        by_voltage = {c["voltage"]: c["id"] for c in circuits}
        assert items[0]["circuit_id"] == by_voltage[220.0]
        assert items[1]["circuit_id"] == by_voltage[110.0]

    def test_a_guest_without_data_gets_one_default_circuit(self):
        items, circuits = app_module.ensure_guest_circuits([], [])
        assert len(circuits) == 1
        assert circuits[0]["voltage"] == 110.0 and circuits[0]["amps"] == 15.0

    def test_an_old_guest_item_keeps_its_voltage_and_gets_a_circuit(self):
        items = [{"id": 1, "name": "AC", "voltage": 220.0, "circuit_id": None}]
        items, circuits = app_module.ensure_guest_circuits(items, [])
        assert len(circuits) == 1
        assert circuits[0]["voltage"] == 220.0
        assert items[0]["circuit_id"] == circuits[0]["id"]

    def test_the_legacy_circuit_setting_is_no_longer_used(self, monkeypatch):
        prefs = FakePrefs({
            app_module.TOKEN_KEY: "",
            "voltspace.circuit.v1": json.dumps({"amps": 20.0, "volts": 220.0}),
        })
        monkeypatch.setitem(app_module.CLIENT, "prefs", prefs)
        monkeypatch.setitem(app_module.CLIENT, "page", None)

        class Store:
            token = ""
            st = {"amps": 15.0, "volts": 110.0, "appliances": [], "circuits": []}

        class FakeApp:
            store = Store()

            def rebuild(self):
                pass

        asyncio.run(app_module._restore_session(FakeApp()))
        assert FakeApp.store.st["amps"] == 15.0
        assert FakeApp.store.st["volts"] == 110.0
        assert not hasattr(app_module, "CIRCUIT_KEY"), "the old settings key should be gone"


class TestSignedInCircuits:
    def test_reload_loads_circuits_and_appliance_circuit_ids(self, monkeypatch, tmp_path):
        def fake_request(path, **kwargs):
            if path == "/appliances/presets":
                return {"presets": PRESET_ROWS, "circuits": [],
                        "default_circuit_amps": 15, "default_voltage": 110}
            if path == "/tariffs":
                return {"plans": [], "default_plan_id": "tw_residential_tiered"}
            if path == "/household/circuits":
                return {"count": 2, "circuits": [dict(ROOM), dict(AC_CIRCUIT)]}
            if path == "/household/appliances":
                return {"appliances": [{
                    "id": 1, "name": "Air conditioner", "power_watts": 900,
                    "hours_per_day": 6, "days_per_month": 30,
                    "voltage": 220.0, "circuit_id": 2}]}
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
        built = app_module.Store(
            prefs_path=str(tmp_path / "prefs.json"), token="test-token"
        )
        assert [c["id"] for c in built.st["circuits"]] == [1, 2]
        assert built.st["appliances"][0]["circuit_id"] == 2

    def test_adding_a_circuit_calls_the_api_and_reloads(self, monkeypatch, tmp_path):
        calls = []

        def fake_request(path, *, method="GET", payload=None, timeout=25, token=None):
            calls.append((method, path))
            if path == "/appliances/presets":
                return {"presets": PRESET_ROWS, "circuits": [],
                        "default_circuit_amps": 15, "default_voltage": 110}
            if path == "/tariffs":
                return {"plans": [], "default_plan_id": "tw_residential_tiered"}
            if path == "/household/circuits" and method == "GET":
                return {"count": 1, "circuits": [dict(ROOM)]}
            if path == "/household/circuits" and method == "POST":
                assert payload == {"name": "Kitchen", "amps": 20.0, "voltage": 220.0,
                                   "is_main": False}
                return {"id": 2, "name": "Kitchen", "amps": 20.0, "voltage": 220.0,
                        "is_main": False, "max_watts": 4400.0}
            if path == "/household/appliances":
                return {"appliances": []}
            raise AssertionError(f"unexpected request {method} {path}")

        monkeypatch.setattr(app_module, "request", fake_request)
        built = app_module.Store(prefs_path=str(tmp_path / "prefs.json"), token="test-token")
        app = app_module.App(FakePage(), store=built)
        app.go("circuits")
        find_field(app, "Circuit name").value = "Kitchen"
        find_field(app, "Breaker (A)").value = "20"
        find_field(app, "Voltage (V)").value = "220"
        find_button(app, "Save circuit").on_tap(None)

        assert ("POST", "/household/circuits") in calls
        assert ("GET", "/household/circuits") in calls


class TestHomeFocus:
    """Home can show the automatic circuit (main / worst) or a picked one."""

    def _store_with_loads(self, store, with_main=True):
        store.st["circuits"] = [dict(ROOM), dict(AC_CIRCUIT)]
        if with_main:
            store.st["circuits"].append(
                {"id": 3, "name": "Main switch", "amps": 50.0, "voltage": 110.0,
                 "is_main": True, "max_watts": 5500.0}
            )
        store.st["circuit_loads"] = [
            {"circuit_id": 1, "name": "Room", "amps": 15.0, "voltage": 110.0,
             "appliance_count": 1, "total_power_watts": 900.0, "limit_watts": 1650.0,
             "usage_percent_of_limit": 54.55, "verdict": "near_limit",
             "severity": "warning"},
            {"circuit_id": 2, "name": "AC", "amps": 15.0, "voltage": 220.0,
             "appliance_count": 1, "total_power_watts": 900.0, "limit_watts": 3300.0,
             "usage_percent_of_limit": 27.27, "verdict": "safe", "severity": "ok"},
        ]
        main = {
            "circuit_id": 3, "name": "Main switch", "amps": 50.0, "voltage": 110.0,
            "limit_watts": 5500.0, "total_power_watts": 1800.0,
            "usage_percent_of_limit": 32.73, "verdict": "safe", "severity": "ok",
        } if with_main else None
        store.st["whole_house"] = {
            "appliance_count": 2, "circuit_count": 2, "total_power_watts": 1800.0,
            "unassigned_appliance_count": 0, "main": main,
        }
        store.st["load"] = main if main else store.st["circuit_loads"][0]
        store.st["focus_circuit_id"] = None
        return store

    def _home_status(self, app):
        labels = set(app_module.STATUS_LABEL.values())
        for node in walk(app.holder.content):
            if isinstance(node, ft.Text) and node.value in labels:
                return str(node.value)
        return None

    def _home_dropdown(self, app):
        return next(
            node for node in walk(app.holder.content) if isinstance(node, ft.Dropdown)
        )

    def _choose(self, app, value):
        dropdown = self._home_dropdown(app)
        dropdown.value = value
        dropdown.on_select(type("E", (), {"control": dropdown})())

    def test_home_lists_auto_and_every_circuit(self, store):
        self._store_with_loads(store)
        app = app_module.App(FakePage(), store=store)
        app.go("home")
        dropdown = self._home_dropdown(app)
        assert [option.key for option in dropdown.options] == ["auto", "1", "2", "3"]
        assert dropdown.value == "auto"

    def test_auto_uses_the_main_switch_when_one_exists(self, store):
        self._store_with_loads(store)
        app = app_module.App(FakePage(), store=store)
        app.go("home")
        assert app_module.focused_load(store.st) is store.st["whole_house"]["main"]
        assert self._home_status(app) == "WITHIN MARGIN"

    def test_choosing_a_circuit_changes_the_home_reading(self, store):
        self._store_with_loads(store)
        app = app_module.App(FakePage(), store=store)
        app.go("home")
        self._choose(app, "1")

        assert store.st["focus_circuit_id"] == 1
        assert app_module.focused_load(store.st)["circuit_id"] == 1
        assert self._home_status(app) == "NEAR LIMIT"
        assert any(
            isinstance(node, ft.Text) and "55% of limit" in str(node.value)
            for node in walk(app.holder.content)
        )

    def test_switching_between_two_circuits_and_back_to_auto(self, store):
        self._store_with_loads(store)
        app = app_module.App(FakePage(), store=store)
        app.go("home")
        self._choose(app, "2")
        assert app_module.focused_load(store.st)["circuit_id"] == 2
        assert self._home_status(app) == "WITHIN MARGIN"

        self._choose(app, "3")
        assert app_module.focused_load(store.st)["circuit_id"] == 3

        self._choose(app, "auto")
        assert store.st["focus_circuit_id"] is None
        assert app_module.focused_load(store.st) is store.st["whole_house"]["main"]

    def test_without_a_main_switch_auto_is_the_worst_circuit(self, store):
        self._store_with_loads(store, with_main=False)
        app = app_module.App(FakePage(), store=store)
        app.go("home")
        assert app_module.focused_load(store.st) is store.st["load"]
        assert self._home_status(app) == "NEAR LIMIT"

    def test_a_vanished_focus_falls_back_to_auto(self, store):
        self._store_with_loads(store)
        store.st["focus_circuit_id"] = 99
        assert app_module.focused_load(store.st) is store.st["load"]
        app = app_module.App(FakePage(), store=store)
        app.go("home")
        assert self._home_dropdown(app).value == "auto"

    def test_a_recalculation_drops_a_vanished_focus(self, store):
        self._store_with_loads(store)
        store.st["appliances"] = [fan_on_room()]
        store.st["focus_circuit_id"] = 99
        store._recalculate()
        assert store.st["focus_circuit_id"] is None
