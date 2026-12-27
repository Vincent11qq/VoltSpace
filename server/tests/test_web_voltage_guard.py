"""The web client keeps appliances and circuits at matching voltages.

With user-defined circuits, an appliance's voltage comes from its circuit. Adding one whose
voltage differs from the selected circuit is refused; the server rejects a stored mismatch
too. Every appliance carries its ``circuit_id`` so the backend can check each circuit on its
own and sum the whole house separately.
"""

from __future__ import annotations

from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
WEB = SERVER.parent / "frontend" / "web"
SOURCE = (WEB / "app.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")


def between(source: str, start: str, end: str) -> str:
    beginning = source.index(start)
    return source[beginning : source.index(end, beginning)]


class TestVoltageRule:
    def test_adding_a_preset_of_another_voltage_is_refused(self):
        preset = between(
            SOURCE, "function addPreset(preset) {",
            "/* ------------------------------------------------------------------ load/save */",
        )
        assert "if (voltageDiffers(preset.voltage))" in preset
        assert "err.voltageAppliance" in preset

    def test_adding_a_custom_appliance_of_another_voltage_is_refused(self):
        assert "if (voltageDiffers(volts))" in SOURCE
        section = between(SOURCE, "if (voltageDiffers(volts))", "if (hours === undefined)")
        assert "err.voltageAppliance" in section
        assert 'describeFieldError("cVolts")' in section

    def test_voltage_comparison_uses_a_tolerance(self):
        fn = between(SOURCE, "function voltageDiffers(", "function applyCircuit")
        assert "> 0.01" in fn

    def test_a_new_appliance_needs_a_circuit(self):
        preset = between(
            SOURCE, "function addPreset(preset) {",
            "/* ------------------------------------------------------------------ load/save */",
        )
        assert "const circuit = selectedCircuit();" in preset
        assert "err.noCircuit" in preset
        assert 'if (!state.circuitId)' in SOURCE
        assert "err.noCircuit" in SOURCE


class TestAssignment:
    def test_presets_and_custom_items_carry_a_circuit_id(self):
        preset = between(
            SOURCE, "function addPreset(preset) {",
            "/* ------------------------------------------------------------------ load/save */",
        )
        assert "circuit_id: circuit.id," in preset
        assert "circuit_id: state.circuitId," in SOURCE
        assert "circuit_id: item.circuit_id ?? null," in SOURCE

    def test_the_saved_household_remembers_the_circuit(self):
        assert "circuit_id: row.circuit_id," in SOURCE

    def test_switching_the_target_circuit_is_a_free_choice(self):
        listener = between(
            SOURCE, '$("circuit").addEventListener("change"', '$("margin").addEventListener',
        )
        assert "applyCircuit(chosen);" in listener
        assert "blocking" not in listener, "a target-circuit switch no longer reassigns appliances"

    def test_old_amps_override_and_circuit_key_are_gone(self):
        assert "ampsLimit" not in SOURCE
        assert "ampsLimit" not in HTML
        assert "circuitKey" not in SOURCE

    def test_the_circuit_form_is_wired(self):
        for element_id in (
            "circuitAddToggle", "circuitEdit", "circuitDelete", "circuitForm",
            "circName", "circAmps", "circVolts", "circMain", "circuitSave",
            "circuitCancel", "circuitMsg", "circuitList", "wholeHouse",
        ):
            assert f'id="{element_id}"' in HTML, f"missing #{element_id} in index.html"
        for listener in (
            '$("circuitAddToggle").addEventListener',
            '$("circuitForm").addEventListener("submit"',
            '$("circuitDelete").addEventListener',
        ):
            assert listener in SOURCE


class TestPerCircuitChecks:
    def test_every_circuit_and_the_whole_house_come_from_the_backend(self):
        assert "/calculate/loads" in SOURCE
        assert "state.circuitLoads = loads.circuits;" in SOURCE
        assert "state.wholeHouse = loads.whole_house;" in SOURCE
        assert "renderCircuitList();" in SOURCE

    def test_the_circuit_list_shows_each_verdict_and_percentage(self):
        fn = between(SOURCE, "function renderCircuitList()", "function renderPresets()")
        assert "circuit.meta" in fn or "circuit-meta" in fn
        assert "verdictLabel(load.verdict)" in fn
        assert "usage_percent_of_limit" in fn

    def test_a_main_switch_is_compared_with_the_whole_house(self):
        assert "whole.main" in SOURCE
        assert "wholeHouse.withMain" in SOURCE
        assert "wholeHouse.total" in SOURCE


class TestGuestCircuits:
    def test_guest_circuits_are_stored_in_this_browser(self):
        assert 'const GUEST_CIRCUITS_KEY = "voltspace.circuits.v1";' in SOURCE
        assert "function readGuestCircuits(" in SOURCE
        assert "function writeGuestCircuits(" in SOURCE

    def test_old_guest_items_get_a_default_circuit_by_voltage(self):
        fn = between(SOURCE, "function ensureGuestHouse()", "/* ------------------------------------------------------------------ network */")
        assert "Default circuit" in fn
        assert "item.circuit_id = circuit.id" in fn
        assert "writeGuestCircuits(circuits)" in fn

    def test_signed_in_households_load_circuits_from_the_api(self):
        fn = between(SOURCE, "async function loadCircuits()", "async function boot()")
        assert 'api("/household/circuits")' in fn
        assert "ensureGuestHouse()" in fn

    def test_the_circuits_are_loaded_before_the_selector_is_built(self):
        boot = between(SOURCE, "async function boot()", "function buildPlanSelect")
        assert boot.index("await loadCircuits();") < boot.index("buildCircuitSelect();")

    def test_login_and_logout_reload_the_circuits(self):
        assert SOURCE.count("await loadCircuits();") >= 3


class TestMessages:
    def test_both_languages_have_the_new_circuit_messages(self):
        for key in ("err.voltageAppliance", "err.noCircuit", "circuit.noData",
                    "wholeHouse.withMain", "circuit.isMain"):
            assert SOURCE.count(f'"{key}":') == 2, f"{key} must be defined in zh and en"
