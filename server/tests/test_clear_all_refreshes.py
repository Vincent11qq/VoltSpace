"""Clear all data must also refresh the Home Screen's Safety Status."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
FRONTEND = SERVER.parent / "frontend"
sys.path.insert(0, str(FRONTEND))

import desktop.app as app_module  # noqa: E402


@pytest.fixture()
def guest_store(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "_persist_guest", lambda store: None)

    def fake_request(path, **kwargs):
        if path == "/appliances/presets":
            return {"presets": [], "circuits": [], "default_circuit_amps": 15,
                    "default_voltage": 110}
        if path == "/tariffs":
            return {"plans": [], "default_plan_id": "x"}
        if path == "/household/dashboard":
            return {"bill": {"total_amount": 309.0, "season_label_en": "Summer"},
                    "consumption": {"total_monthly_kwh": 162.0,
                                    "appliances": [{"monthly_kwh": 162.0}]},
                    "summary": {"effective_rate_per_kwh": 2.0},
                    "recommendations": {"recommendations": []}}
        if path == "/calculate/load":
            return {"verdict": "near_limit", "total_power_watts": 900.0, "limit_watts": 1650.0}
        raise AssertionError(f"unexpected {path}")

    monkeypatch.setattr(app_module, "request", fake_request)
    store = app_module.Store(prefs_path=str(tmp_path / "prefs.json"))
    store.st["appliances"] = [
        {"id": 1, "name": "AC", "icon": "air_conditioner", "watts": 900, "hours": 6,
         "days": 30, "on": True, "kwh": 0.0}
    ]
    store._recalculate()
    yield store


class TestClearAll:
    def test_the_safety_status_is_reset_after_clear(self, guest_store):
        store = guest_store
        assert store.st["load"].get("verdict") == "near_limit", "precondition: loaded"

        store.clear()

        assert store.st["appliances"] == []
        assert store.st["load"] == {}, "stale /calculate/load verdict survived the clear"
        assert store.st["bill"] == 0.0
        assert store.st["total_kwh"] == 0.0

    def test_home_shows_the_neutral_state_after_clear(self, guest_store):
        store = guest_store
        store.clear()
        pct, key, used, limit = app_module.safety_of(store.st)
        assert key == "none"
        assert used == 0.0 and limit == 0.0
        assert app_module.STATUS_LABEL[key] == "NO LIMIT SET"
