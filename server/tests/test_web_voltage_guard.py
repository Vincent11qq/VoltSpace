"""The web client applies the same voltage rule as the Flet client.

A load check adds currents at one voltage: an appliance whose voltage differs from the
selected circuit is refused, the circuit cannot be switched under existing appliances of
another voltage, and the chosen circuit is remembered so a reload does not silently reset a
220 V household to 110 V. The circuit <option> values must identify amps AND volts, because
110 V / 15 A and 220 V / 15 A used to collide on the value "15".
"""

from __future__ import annotations

from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
WEB = SERVER.parent / "frontend" / "web"
SOURCE = (WEB / "app.js").read_text(encoding="utf-8")


def between(source: str, start: str, end: str) -> str:
    beginning = source.index(start)
    return source[beginning : source.index(end, beginning)]


class TestCircuitIdentity:
    def test_option_values_identify_amps_and_volts(self):
        assert "option.value = circuitKey(circuit);" in SOURCE

    def test_the_old_amps_only_value_is_gone(self):
        assert "option.value = String(circuit.amps);" not in SOURCE

    def test_circuits_sharing_15_amps_no_longer_collide(self):
        assert "const circuitKey = (circuit) => `${circuit.amps}:${circuit.voltage}`;" in SOURCE

    def test_the_change_handler_looks_up_the_full_key(self):
        handler = between(SOURCE, '$("circuit").addEventListener("change"', '$("ampsLimit")')
        assert "circuitKey(c) === event.target.value" in handler


class TestVoltageGuard:
    def test_adding_a_preset_of_another_voltage_is_refused(self):
        preset = between(SOURCE, "function addPreset(preset) {", "/* ------------------------------------------------------------------ load/save */")
        assert "if (voltageDiffers(preset.voltage))" in preset
        assert 'err.voltageAppliance' in preset

    def test_adding_a_custom_appliance_of_another_voltage_is_refused(self):
        assert "if (voltageDiffers(volts))" in SOURCE
        # the message is shown and the voltage field highlighted
        section = between(SOURCE, "if (voltageDiffers(volts))", "if (hours === undefined)")
        assert 'err.voltageAppliance' in section
        assert 'describeFieldError("cVolts")' in section

    def test_switching_the_circuit_under_existing_appliances_is_refused(self):
        handler = between(SOURCE, '$("circuit").addEventListener("change"', '$("ampsLimit")')
        assert "voltageDiffers(item.voltage, chosen.voltage)" in handler
        assert "err.voltageCircuit" in handler
        assert "event.target.value = state.circuitKey" in handler

    def test_a_matching_voltage_is_allowed(self):
        assert "function voltageDiffers(" in SOURCE
        assert "> 0.01" in between(SOURCE, "function voltageDiffers(", "function readCircuitSettings")


class TestCircuitIsRemembered:
    def test_the_choice_is_written_to_localstorage(self):
        assert 'const CIRCUIT_KEY = "voltspace.circuit.v1";' in SOURCE
        writer = between(SOURCE, "function writeCircuitSettings()", "function applyCircuit")
        assert "localStorage.setItem(" in writer
        assert "CIRCUIT_KEY" in writer

    def test_the_choice_is_restored_at_boot(self):
        boot = between(SOURCE, "async function boot()", "function buildPlanSelect")
        assert "readCircuitSettings()" in boot
        assert "state.circuitKey = savedCircuit.key" in boot

    def test_the_voltage_field_defaults_to_the_circuit(self):
        assert "$(\"cVolts\").value = String(circuitVolts());" in SOURCE


class TestMessages:
    def test_both_languages_have_the_voltage_messages(self):
        # one definition per language (usages use t("err.…", …) without a colon)
        assert SOURCE.count('"err.voltageAppliance":') == 2
        assert SOURCE.count('"err.voltageCircuit":') == 2
