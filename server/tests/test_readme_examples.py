"""README example rows must add up (caught a mislabelled "500 度 = 945.18" row once)."""

from __future__ import annotations

import io
import re
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
REPO = SERVER.parent
sys.path.insert(0, str(SERVER))

from app.calculators.electricity_bill import calculate_bill  # noqa: E402

README = REPO / "README.md"
ROW = re.compile(r"夏月\s*\*{0,2}([\d.]+)\s*度")


def _summer_rows() -> list[tuple[float, str]]:
    found = []
    for line in io.open(README, encoding="utf-8").read().splitlines():
        match = ROW.search(line)
        if match:
            found.append((float(match.group(1)), line))
    return found


class TestSummerRows:
    def test_the_table_has_some_rows(self):
        assert _summer_rows(), "no '夏月 N 度' rows in the README verification table"

    def test_every_row_quotes_the_bill_the_calculator_produces(self):
        for kwh, line in _summer_rows():
            bill = calculate_bill(kwh, month=7, plan_id="tw_residential_tiered")
            expected = f"{bill['total_amount']:,.2f}"
            assert expected in line, f"{kwh} 度 should be {expected} 元, row says: {line.strip()}"

    def test_the_old_mislabelled_row_is_gone(self):
        assert "夏月 500 度（`tw_residential_tiered`）| 總額 **945.18**" not in io.open(
            README, encoding="utf-8"
        ).read()

    def test_500_kwh_is_1395_10(self):
        assert calculate_bill(500, month=7, plan_id="tw_residential_tiered")["total_amount"] == 1395.1
