"""PUT must accept the new fields too - editing is how people actually add an exception."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


CREATE = {
    "name": "Air conditioner",
    "power_watts": 900,
    "hours_per_day": 6,
    "days_per_month": 30,
    "voltage": 110,
}


class TestUpdateAcceptsExceptions:
    def test_put_stores_extra_hours_and_overrides(self, client):
        created = client.post("/household/appliances", json={"appliance": CREATE})
        assert created.status_code == 201, created.text
        appliance_id = created.json()["id"]

        response = client.put(
            f"/household/appliances/{appliance_id}",
            json={
                "extra_hours": 20,
                "overrides": [{"date": "2026-12-05", "hours": 12}],
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["extra_hours"] == pytest.approx(20.0)
        assert body["overrides"] == [{"date": "2026-12-05", "hours": 12.0}]

    def test_the_list_endpoint_returns_them(self, client):
        created = client.post(
            "/household/appliances",
            json={
                "appliance": {
                    **CREATE,
                    "extra_hours": 5,
                    "overrides": [{"date": "2026-12-07", "hours": 15}],
                }
            },
        )
        assert created.status_code == 201, created.text

        listing = client.get("/household/appliances").json()
        assert listing["appliances"][0]["extra_hours"] == pytest.approx(5.0)
        assert listing["appliances"][0]["overrides"] == [{"date": "2026-12-07", "hours": 15.0}]

    def test_the_dashboard_reflects_an_exception(self, client):
        client.post(
            "/household/appliances",
            json={
                "appliance": {
                    **CREATE,
                    "overrides": [{"date": "2026-12-05", "hours": 12}],
                }
            },
        )
        dashboard = client.post(
            "/household/dashboard",
            json={"month": 12, "load_limit_amps": 15, "voltage": 110,
                  "include_recommendations": False},
        ).json()

        entry = dashboard["consumption"]["appliances"][0]
        # (30 - 1) * 6 + 12 = 186 hours
        assert entry["monthly_hours"] == pytest.approx(186.0)
        assert entry["override_days"] == 1
        assert dashboard["consumption"]["total_monthly_kwh"] == pytest.approx(186 * 0.9)

    def test_a_bad_date_is_rejected_with_a_field(self, client):
        created = client.post("/household/appliances", json={"appliance": CREATE})
        appliance_id = created.json()["id"]
        response = client.put(
            f"/household/appliances/{appliance_id}",
            json={"overrides": [{"date": "2026-02-30", "hours": 3}]},
        )
        assert response.status_code in (400, 422)
