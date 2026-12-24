"""Checks on the committed results: the survey is reproducible and the fitted trees match it."""
import csv
import json
from pathlib import Path

import pytest

from ptm import survey

R = Path(__file__).resolve().parents[1] / "results"
ROWS = json.loads((R / "catalog.json").read_text())


def test_survey_is_deterministic(tmp_path, monkeypatch):
    (tmp_path / "results").mkdir()
    monkeypatch.setattr(survey, "ROOT", tmp_path)
    survey.main()
    for f in ("survey.csv", "specimens.json"):
        assert (tmp_path / "results" / f).read_text() == (R / f).read_text()


def test_survey_is_plausible():
    rows = list(csv.DictReader((R / "survey.csv").open()))
    assert len(rows) == 120
    for r in rows:
        assert 0 <= float(r["crown_base_height_m"]) < float(r["height_m"]) < 45
        assert 0.5 < float(r["crown_diameter_m"]) < 30


def test_catalog_is_complete():
    assert len(ROWS) == len({r["id"] for r in ROWS}) == 336
    assert sum(r["variant"] == "base" for r in ROWS) == 144


@pytest.mark.parametrize("key,tol", [("H", 0.02), ("cd", 0.02), ("dbh", 0.05)])
def test_final_models_match_the_survey(key, tol):
    # height and crown are stretched to match; DBH follows the crown stretch, so a few trees stay up to 5% off
    off = {r["id"]: r["model"][key] / r["target"][key] - 1 for r in ROWS}
    assert {i: round(v, 3) for i, v in off.items() if abs(v) > tol} == {}


def test_stretch_is_small():
    assert max(abs(r["scale"][k] - 1) for r in ROWS for k in ("xz", "y")) < 0.15
