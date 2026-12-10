"""Exception days and extra hours: model, validation, persistence, API contract."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from app.calculators.consumption import (  # noqa: E402
    calculate_consumption,
    days_in_month,
    monthly_hours,
    parse_overrides,
)
from app.schemas import ApplianceIn  # noqa: E402
from app.store import ApplianceStore, to_api_appliance  # noqa: E402

BASE = {"name": "Air conditioner", "power_watts": 900, "hours_per_day": 6, "days_per_month": 30}


class TestDaysInMonth:
    @pytest.mark.parametrize(
        "month,expected",
        [(1, 31), (2, 28), (4, 30), (12, 31)],
    )
    def test_non_leap_year(self, month, expected):
        assert days_in_month(month, 2026) == expected

    def test_leap_february(self):
        assert days_in_month(2, 2024) == 29

    def test_without_a_year_february_reports_its_maximum(self):
        assert days_in_month(2) == 29

    def test_it_rejects_month_13(self):
        with pytest.raises(Exception):
            days_in_month(13)


class TestParseOverrides:
    def test_it_returns_sorted_pairs(self):
        parsed = parse_overrides(
            [{"date": "2026-12-06", "hours": 12}, {"date": "2026-12-05", "hours": 10}]
        )
        assert parsed == [("2026-12-05", 10.0), ("2026-12-06", 12.0)]

    def test_a_repeated_date_keeps_the_last_value(self):
        parsed = parse_overrides(
            [{"date": "2026-12-05", "hours": 8}, {"date": "2026-12-05", "hours": 12}]
        )
        assert parsed == [("2026-12-05", 12.0)]

    def test_an_impossible_date_is_rejected(self):
        with pytest.raises(Exception):
            parse_overrides([{"date": "2026-02-30", "hours": 4}])

    def test_hours_outside_a_day_are_rejected(self):
        with pytest.raises(Exception):
            parse_overrides([{"date": "2026-12-05", "hours": 25}])

    def test_none_means_no_exceptions(self):
        assert parse_overrides(None) == []


class TestMonthlyHours:
    def test_the_baseline_is_unchanged_without_exceptions(self):
        hours, days = monthly_hours(6, 30)
        assert (hours, days) == (180.0, 0)

    def test_an_exception_replaces_that_day(self):
        # 30 days at 6 h, but one day ran 12 h: 29*6 + 12
        hours, days = monthly_hours(6, 30, [("2026-12-05", 12)], 0)
        assert hours == 29 * 6 + 12
        assert days == 1

    def test_extra_hours_add_on_top(self):
        hours, _ = monthly_hours(6, 30, [], 20)
        assert hours == 200.0

    def test_exceptions_are_scoped_to_the_month(self):
        overrides = [("2026-12-05", 12), ("2026-07-01", 24)]
        winter, days = monthly_hours(6, 30, overrides, 0, month=12)
        assert (winter, days) == (29 * 6 + 12, 1)
        summer, days = monthly_hours(6, 30, overrides, 0, month=7)
        assert (summer, days) == (29 * 6 + 24, 1)

    def test_more_exceptions_than_days_cannot_go_negative(self):
        overrides = [(f"2026-12-{day:02d}", 1) for day in range(1, 29)] + [
            ("2026-11-01", 1),
            ("2026-11-02", 1),
            ("2026-11-03", 1),
        ]
        hours, days = monthly_hours(2, 5, overrides, 0, month=12)
        # November entries are out of scope; the 28 December ones still count, and the
        # baseline is clamped at zero instead of going negative.
        assert hours == 28.0


class TestConsumption:
    def test_the_bill_of_a_normal_month_is_unchanged(self):
        result = calculate_consumption(BASE)
        assert result["total_monthly_kwh"] == pytest.approx(162.0)

    def test_exception_days_change_the_total(self):
        payload = {**BASE, "overrides": [{"date": "2026-12-05", "hours": 12}]}
        result = calculate_consumption(payload, month=12)
        assert result["total_monthly_kwh"] == pytest.approx((29 * 6 + 12) * 0.9)
        entry = result["appliances"][0]
        assert entry["override_days"] == 1
        assert entry["monthly_hours"] == pytest.approx(186.0)

    def test_extra_hours_change_the_total(self):
        payload = {**BASE, "extra_hours": 20}
        result = calculate_consumption(payload)
        assert result["total_monthly_kwh"] == pytest.approx(200 * 0.9)

    def test_the_daily_average_stays_consistent(self):
        payload = {**BASE, "extra_hours": 30}
        entry = calculate_consumption(payload)["appliances"][0]
        assert entry["daily_kwh"] * 30 == pytest.approx(entry["monthly_kwh"])

    def test_a_bad_override_is_a_validation_error_with_a_field(self):
        from app.calculators import consumption as module

        with pytest.raises(module.ValidationError) as caught:
            calculate_consumption({**BASE, "overrides": [{"date": "nope", "hours": 3}]})
        assert caught.value.field_name == "overrides[0].date"

    def test_the_api_model_accepts_both_fields(self):
        model = ApplianceIn(
            name="AC",
            power_watts=900,
            hours_per_day=6,
            extra_hours=5,
            overrides=[{"date": "2026-12-05", "hours": 12}],
        )
        assert model.extra_hours == 5
        assert model.overrides[0].date == "2026-12-05"


class TestPersistence:
    def test_overrides_survive_a_round_trip(self, tmp_path):
        store = ApplianceStore(tmp_path / "t.db")
        row = store.add_appliance(
            {**BASE, "extra_hours": 20,
             "overrides": [{"date": "2026-12-05", "hours": 12}]}
        )
        api = to_api_appliance(row)
        assert api["extra_hours"] == pytest.approx(20.0)
        assert api["overrides"] == [{"date": "2026-12-05", "hours": 12.0}]

    def test_an_old_database_is_migrated_in_place(self, tmp_path):
        """Adding a feature must not require deleting the user's data."""

        import sqlite3

        path = tmp_path / "old.db"
        connection = sqlite3.connect(path)
        connection.execute(
            """CREATE TABLE appliances (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   name TEXT NOT NULL, category TEXT, power_watts REAL NOT NULL,
                   hours_per_day REAL NOT NULL, days_per_month INTEGER NOT NULL DEFAULT 30,
                   quantity INTEGER NOT NULL DEFAULT 1, voltage REAL, power_factor REAL,
                   created_at TEXT, updated_at TEXT)"""
        )
        connection.execute(
            "INSERT INTO appliances (name, power_watts, hours_per_day) VALUES ('Fan', 50, 8)"
        )
        connection.commit()
        connection.close()

        store = ApplianceStore(path)
        rows = store.list_appliances()
        assert len(rows) == 1, "the existing row must survive"
        assert rows[0]["extra_hours"] == 0
        assert to_api_appliance(rows[0])["overrides"] == []
