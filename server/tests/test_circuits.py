"""User-defined circuits: storage, API CRUD, bootstrap of old data, multi-circuit loads."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.calculators.load_estimator import estimate_circuit_loads
from app.main import app
from app.store import ApplianceStore, to_api_appliance


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def add_appliance(client, **fields):
    payload = {
        "name": "Appliance",
        "power_watts": 100,
        "hours_per_day": 1,
        "days_per_month": 30,
        **fields,
    }
    return client.post("/household/appliances", json={"appliance": payload})


def default_circuit(client):
    return client.get("/household/circuits").json()["circuits"][0]


class TestDefaultCircuits:
    def test_new_household_gets_a_default_circuit(self, client):
        response = client.get("/household/circuits")
        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 1
        circuit = body["circuits"][0]
        assert circuit["name"] == "Default circuit"
        assert circuit["amps"] == 15
        assert circuit["voltage"] == 110
        assert circuit["is_main"] is False
        assert circuit["max_watts"] == 1650

    def test_legacy_appliances_get_default_circuits_per_voltage(self, client):
        # Save appliances first (exactly what the old app did: no circuit at all).
        assert add_appliance(client, name="PC", voltage=110).status_code == 201
        assert add_appliance(client, name="AC", voltage=220).status_code == 201

        circuits = client.get("/household/circuits").json()["circuits"]
        assert len(circuits) == 2
        by_voltage = {c["voltage"]: c for c in circuits}
        assert set(by_voltage) == {110.0, 220.0}
        assert all(c["amps"] == 15 and not c["is_main"] for c in circuits)

        rows = client.get("/household/appliances").json()["appliances"]
        assigned = {row["name"]: row["circuit_id"] for row in rows}
        assert assigned["PC"] == by_voltage[110.0]["id"]
        assert assigned["AC"] == by_voltage[220.0]["id"]

    def test_the_default_circuit_is_only_created_once(self, client):
        first = client.get("/household/circuits").json()
        second = client.get("/household/circuits").json()
        assert first["count"] == second["count"] == 1
        assert [c["id"] for c in first["circuits"]] == [c["id"] for c in second["circuits"]]


class TestCircuitCrud:
    def test_create_update_and_delete_a_circuit(self, client):
        created = client.post(
            "/household/circuits", json={"name": "Kitchen", "amps": 20, "voltage": 110}
        )
        assert created.status_code == 201
        kitchen = created.json()
        assert kitchen["name"] == "Kitchen"
        assert kitchen["max_watts"] == 2200.0

        renamed = client.put(
            f"/household/circuits/{kitchen['id']}",
            json={"name": "Kitchen sockets", "amps": 20},
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Kitchen sockets"

        deleted = client.delete(f"/household/circuits/{kitchen['id']}")
        assert deleted.status_code == 200
        assert client.get("/household/circuits").json()["count"] == 1
        assert client.delete(f"/household/circuits/{kitchen['id']}").status_code == 404

    def test_voltage_and_main_switch_are_guarded_while_appliances_are_on_it(self, client):
        default = default_circuit(client)
        kitchen = client.post(
            "/household/circuits", json={"name": "Kitchen", "amps": 20, "voltage": 110}
        ).json()
        kettle = add_appliance(
            client, name="Kettle", power_watts=1500, voltage=110, circuit_id=kitchen["id"]
        )
        assert kettle.status_code == 201

        # Amps can change while the circuit is in use.
        amps = client.put(f"/household/circuits/{kitchen['id']}", json={"amps": 25})
        assert amps.status_code == 200 and amps.json()["amps"] == 25

        voltage = client.put(f"/household/circuits/{kitchen['id']}", json={"voltage": 220})
        assert voltage.status_code == 400
        assert "voltage" in voltage.json()["message"]

        main = client.put(f"/household/circuits/{kitchen['id']}", json={"is_main": True})
        assert main.status_code == 400
        assert "main switch" in main.json()["message"]

        in_use = client.delete(f"/household/circuits/{kitchen['id']}")
        assert in_use.status_code == 400
        assert "still has" in in_use.json()["message"]

        # Move the kettle away, then the circuit can be changed and deleted.
        row = client.get("/household/appliances").json()["appliances"][0]
        other = default
        moved = client.put(
            f"/household/appliances/{row['id']}", json={"circuit_id": other["id"]}
        )
        assert moved.status_code == 200 and moved.json()["circuit_id"] == other["id"]
        assert client.put(f"/household/circuits/{kitchen['id']}", json={"voltage": 220}).status_code == 200
        assert client.delete(f"/household/circuits/{kitchen['id']}").status_code == 200

    def test_only_one_circuit_is_the_main_switch(self, client):
        first = client.post(
            "/household/circuits",
            json={"name": "Main A", "amps": 50, "voltage": 110, "is_main": True},
        ).json()
        second = client.post(
            "/household/circuits",
            json={"name": "Main B", "amps": 60, "voltage": 110, "is_main": True},
        ).json()
        circuits = client.get("/household/circuits").json()["circuits"]
        mains = [c for c in circuits if c["is_main"]]
        assert [c["id"] for c in mains] == [second["id"]]


class TestApplianceCircuits:
    def test_a_missing_voltage_is_filled_from_the_circuit(self, client):
        circuit = default_circuit(client)
        created = add_appliance(client, name="Fan", power_watts=45, circuit_id=circuit["id"])
        assert created.status_code == 201
        row = created.json()
        assert row["circuit_id"] == circuit["id"]
        assert row["voltage"] == 110

    def test_a_voltage_that_does_not_match_the_circuit_is_rejected(self, client):
        circuit = default_circuit(client)
        created = add_appliance(
            client, name="Bad AC", power_watts=900, voltage=220, circuit_id=circuit["id"]
        )
        assert created.status_code == 400
        assert "does not match circuit" in created.json()["message"]

    def test_an_unknown_circuit_is_a_404(self, client):
        client.get("/household/circuits")
        created = add_appliance(client, name="Ghost", circuit_id=9999)
        assert created.status_code == 404
        assert created.json()["code"] == "circuit_not_found"

    def test_the_main_switch_cannot_hold_appliances(self, client):
        client.get("/household/circuits")
        main = client.post(
            "/household/circuits",
            json={"name": "Main", "amps": 50, "voltage": 110, "is_main": True},
        ).json()
        created = add_appliance(client, name="On main", circuit_id=main["id"])
        assert created.status_code == 400
        assert "main switch" in created.json()["message"]

    def test_replace_sends_the_circuit_id_through(self, client):
        circuit = default_circuit(client)
        body = {
            "appliances": [
                {"name": "PC", "power_watts": 250, "hours_per_day": 6,
                 "days_per_month": 30, "circuit_id": circuit["id"]}
            ]
        }
        replaced = client.put("/household/appliances", json=body)
        assert replaced.status_code == 200
        row = replaced.json()["appliances"][0]
        assert row["circuit_id"] == circuit["id"]
        assert row["voltage"] == 110


class TestMultiCircuitLoads:
    def test_each_circuit_is_checked_and_the_whole_house_is_summed(self, client):
        body = {
            "circuits": [
                {"id": 1, "name": "Room sockets", "amps": 15, "voltage": 110},
                {"id": 2, "name": "AC", "amps": 15, "voltage": 220},
                {"id": 3, "name": "Main switch", "amps": 50, "voltage": 110, "is_main": True},
            ],
            "appliances": [
                {"name": "Hair dryer", "power_watts": 1200, "hours_per_day": 1, "voltage": 110,
                 "circuit_id": 1},
                {"name": "PC", "power_watts": 250, "hours_per_day": 1, "voltage": 110,
                 "circuit_id": 1},
                {"name": "AC", "power_watts": 900, "hours_per_day": 1, "voltage": 220,
                 "circuit_id": 2},
                {"name": "Lamp", "power_watts": 20, "hours_per_day": 1, "quantity": 2,
                 "voltage": 110},
            ],
        }
        response = client.post("/calculate/loads", json=body)
        assert response.status_code == 200
        data = response.json()

        assert [c["name"] for c in data["circuits"]] == ["Room sockets", "AC"]
        room, ac = data["circuits"]
        assert room["appliance_count"] == 2
        assert room["appliance_names"] == ["Hair dryer", "PC"]
        assert room["estimated_total_current_amps"] == pytest.approx(13.1818, rel=1e-4)
        assert room["usage_percent_of_limit"] == pytest.approx(87.88, rel=1e-3)
        assert room["verdict"] == "near_limit"
        assert room["limit_watts"] == 1650
        assert ac["appliance_count"] == 1
        assert ac["limit_watts"] == 3300
        assert ac["verdict"] == "safe"

        whole = data["whole_house"]
        assert whole["appliance_count"] == 4
        assert whole["circuit_count"] == 2
        assert whole["total_power_watts"] == 2390.0
        assert whole["unassigned_appliance_count"] == 1
        assert whole["main"]["name"] == "Main switch"
        assert whole["main"]["limit_watts"] == 5500.0
        assert whole["main"]["usage_percent_of_limit"] == pytest.approx(43.45, rel=1e-3)
        assert whole["main"]["verdict"] == "safe"

    def test_without_a_main_switch_there_is_only_the_total(self, client):
        body = {
            "circuits": [{"id": 1, "name": "Room", "amps": 15, "voltage": 110}],
            "appliances": [
                {"name": "PC", "power_watts": 250, "hours_per_day": 1, "voltage": 110,
                 "circuit_id": 1}
            ],
        }
        whole = client.post("/calculate/loads", json=body).json()["whole_house"]
        assert whole["main"] is None
        assert whole["total_power_watts"] == 250
        assert whole["circuit_count"] == 1

    def test_the_main_switch_uses_the_safety_margin(self, client):
        result = estimate_circuit_loads(
            [
                {"id": 1, "name": "Room", "amps": 15, "voltage": 110},
                {"id": 2, "name": "Main", "amps": 20, "voltage": 110, "is_main": True},
            ],
            [{"name": "Heater", "power_watts": 1700, "hours_per_day": 1, "circuit_id": 1}],
            safety_margin=0.7,
        )
        assert result["whole_house"]["main"]["limit_watts"] == 2200
        assert result["whole_house"]["main"]["usage_percent_of_limit"] == pytest.approx(77.27, rel=1e-3)
        assert result["whole_house"]["main"]["verdict"] == "near_limit"


class TestCircuitStore:
    def test_circuits_and_appliance_assignment_round_trip(self, tmp_path):
        store = ApplianceStore(tmp_path / "db.sqlite")
        circuit = store.add_circuit({"name": "Room", "amps": 20, "voltage": 110})
        row = store.add_appliance(
            {
                "name": "PC",
                "power_watts": 250,
                "hours_per_day": 6,
                "days_per_month": 30,
                "voltage": 110,
                "circuit_id": circuit["id"],
            }
        )
        assert row["circuit_id"] == circuit["id"]
        assert store.list_appliances()[0]["circuit_id"] == circuit["id"]
        assert to_api_appliance(store.list_appliances()[0])["circuit_id"] == circuit["id"]

        updated = store.update_circuit(circuit["id"], {"amps": 25, "name": "Room 2"})
        assert updated["amps"] == 25 and updated["name"] == "Room 2"
        assert store.list_circuits()[0]["amps"] == 25

    def test_households_do_not_see_each_others_circuits(self, tmp_path):
        path = tmp_path / "db.sqlite"
        alice = ApplianceStore(path, household_id="alice")
        bob = ApplianceStore(path, household_id="bob")
        circuit = alice.add_circuit({"name": "Alice circuit", "amps": 15, "voltage": 110})
        assert bob.list_circuits() == []
        assert bob.get_circuit(circuit["id"]) is None

    def test_an_old_appliance_table_gets_the_circuit_id_column(self, tmp_path):
        path = tmp_path / "old.db"
        connection = sqlite3.connect(path)
        connection.executescript(
            """
            CREATE TABLE appliances (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                power_watts REAL NOT NULL,
                hours_per_day REAL NOT NULL,
                days_per_month INTEGER NOT NULL DEFAULT 30,
                quantity INTEGER NOT NULL DEFAULT 1,
                voltage REAL,
                power_factor REAL,
                extra_hours REAL NOT NULL DEFAULT 0,
                overrides TEXT NOT NULL DEFAULT '[]',
                household_id TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            INSERT INTO appliances (name, power_watts, hours_per_day, voltage)
            VALUES ('Old AC', 900, 6, 220);
            """
        )
        connection.commit()
        connection.close()

        store = ApplianceStore(path)
        assert store.list_appliances()[0]["circuit_id"] is None
        circuit = store.add_circuit({"name": "AC circuit", "amps": 15, "voltage": 220})
        store.update_appliance(1, {"circuit_id": circuit["id"]})
        assert store.list_appliances()[0]["circuit_id"] == circuit["id"]
