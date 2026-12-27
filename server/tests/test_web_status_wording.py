"""The web's Safety Status uses the same neutral labels as Flet.

It used to print "STATUS: SAFE", "WARNING: HIGH LOAD" and "DANGER: CIRCUIT OVERLOADED".
A load estimate must not claim that a circuit is safe, so the labels are now WITHIN MARGIN /
NEAR LIMIT / OVER LIMIT / NO LIMIT SET (localised), while the API's verdict values stay
safe / near_limit / over_limit / no_limit.
"""

from __future__ import annotations

import re
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
WEB = SERVER.parent / "frontend" / "web"
SOURCE = (WEB / "app.js").read_text(encoding="utf-8")


class TestNeutralLabels:
    def test_the_safe_danger_wording_is_gone(self):
        assert "STATUS: SAFE" not in SOURCE
        assert "WARNING: HIGH LOAD" not in SOURCE
        assert "DANGER: CIRCUIT OVERLOADED" not in SOURCE

    def test_no_uppercase_safe_word_is_shown(self):
        assert re.search(r"\bSAFE\b", SOURCE) is None

    def test_every_verdict_maps_to_a_translated_label(self):
        assert 'safe: t("verdict.within")' in SOURCE
        assert 'near_limit: t("verdict.near")' in SOURCE
        assert 'over_limit: t("verdict.over")' in SOURCE
        assert 'no_limit: t("verdict.noLimit")' in SOURCE

    def test_the_api_values_are_still_the_same(self):
        # the mapping keys stay unchanged; only the displayed text moved to i18n
        assert "function verdictLabel(verdict)" in SOURCE
        assert "selected ? verdictLabel(selected.verdict)" in SOURCE


class TestLabelsInBothLanguages:
    def test_english_labels_match_flet(self):
        for label in ("WITHIN MARGIN", "NEAR LIMIT", "OVER LIMIT", "NO LIMIT SET"):
            assert f': "{label}"' in SOURCE

    def test_both_languages_define_the_four_labels(self):
        for key in ("verdict.within", "verdict.near", "verdict.over", "verdict.noLimit"):
            # dictionary definitions carry the colon; usages are t("verdict.…")
            assert SOURCE.count(f'"{key}":') == 2, f"{key} must be defined in zh and en"

    def test_the_status_is_not_blank_in_either_language(self):
        assert 'selected ? verdictLabel(selected.verdict) : t("verdict.noLimit")' in SOURCE
