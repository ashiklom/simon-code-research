"""Simulate a small tree inventory around New Haven, CT, and pick the 18 trees to model.

Everything here is invented: no real tree is described. ``python -m ptm.survey`` writes
``results/survey.csv``, ``results/survey.geojson`` and ``results/specimens.json``.
"""
import csv
import json
import math
from pathlib import Path

import numpy as np

from .allometry import SETTING_CROWN, SETTING_HEIGHT, crown_m, height_m

ROOT = Path(__file__).resolve().parents[2]
SEED = 20261224

SPECIES = {
    "ACPL": dict(common="Norway maple", scientific="Acer platanoides", n=26, evergreen=False),
    "QUPA": dict(common="Pin oak", scientific="Quercus palustris", n=22, evergreen=False),
    "GLTR": dict(common="Honeylocust", scientific="Gleditsia triacanthos var. inermis", n=20, evergreen=False),
    "ACRU": dict(common="Red maple", scientific="Acer rubrum", n=20, evergreen=False),
    "QURU": dict(common="Northern red oak", scientific="Quercus rubra", n=16, evergreen=False),
    "PIST": dict(common="Eastern white pine", scientific="Pinus strobus", n=16, evergreen=True),
}
# Median DBH (cm) and log-sd of each size class
STAGES = {"juvenile": (7, 0.22), "mid": (26, 0.18), "mature": (62, 0.16)}
STAGE_P = (0.30, 0.38, 0.32)
SETTINGS = ("street", "park", "forest")
SETTING_P = {
    "ACPL": (0.80, 0.15, 0.05), "QUPA": (0.70, 0.25, 0.05), "GLTR": (0.90, 0.10, 0.00),
    "ACRU": (0.50, 0.25, 0.25), "QURU": (0.30, 0.35, 0.35), "PIST": (0.05, 0.55, 0.40),
}
# Setting wanted for the modelled specimens: open-grown, where the crown form shows
SPECIMEN_SETTING = {"ACPL": "street", "QUPA": "street", "GLTR": "street", "ACRU": "street", "QURU": "park", "PIST": "park"}
# Approximate centres (lon, lat) of places used only to scatter the points plausibly
PLACES = {
    "street": [("Downtown", -72.926, 41.308), ("East Rock", -72.911, 41.323), ("Westville", -72.957, 41.327), ("Fair Haven", -72.895, 41.309)],
    "park": [("Edgewood Park", -72.951, 41.316), ("Wooster Square", -72.917, 41.304), ("East Shore Park", -72.894, 41.272)],
    "forest": [("East Rock Park", -72.904, 41.330), ("West Rock Ridge", -72.963, 41.344)],
}
CONDITIONS = ("Excellent", "Good", "Fair", "Poor")
# Crown base as a fraction of height, open-grown and unpruned (juvenile, mature)
BASE_FRAC = {"ACPL": (0.28, 0.18), "QUPA": (0.18, 0.13), "GLTR": (0.32, 0.24), "ACRU": (0.25, 0.20), "QURU": (0.27, 0.20), "PIST": (0.10, 0.20)}


def simulate(seed=SEED):
    rng = np.random.default_rng(seed)
    rows = []
    for code, sp in SPECIES.items():
        for _ in range(sp["n"]):
            stage = str(rng.choice(list(STAGES), p=STAGE_P))
            med, sd = STAGES[stage]
            dbh = float(med * math.exp(rng.normal(0, sd)))
            setting = str(rng.choice(SETTINGS, p=SETTING_P[code]))
            open_grown = 1 if setting == "forest" else min(1, 0.72 + 0.28 * dbh / 25)  # stouter saplings in the open
            h = height_m(code, dbh) * SETTING_HEIGHT[setting] * open_grown * math.exp(rng.normal(0, 0.09))
            cd = crown_m(code, dbh) * SETTING_CROWN[setting] * math.exp(rng.normal(0, 0.10))
            age = min(1, (dbh - 5) / 50)
            frac = BASE_FRAC[code][0] * (1 - age) + BASE_FRAC[code][1] * age
            cbh = h * (rng.uniform(0.42, 0.58) if setting == "forest" else frac * math.exp(rng.normal(0, 0.12)))
            if setting == "street":  # pruned for people and vehicles once the tree is tall enough
                cbh = max(cbh, min(0.38 * h, rng.uniform(2.3, 3.0)))
            cbh = min(cbh, 0.6 * h)
            cond = str(rng.choice(CONDITIONS, p=(0.15, 0.50, 0.27, 0.08)))
            transp = {"Excellent": 10, "Good": 15, "Fair": 30, "Poor": 50}[cond] + 5 * int(rng.integers(-1, 2))
            place, lon, lat = PLACES[setting][int(rng.integers(len(PLACES[setting])))]
            rows.append(dict(
                species_code=code, common_name=sp["common"], scientific_name=sp["scientific"], size_class=stage,
                dbh_cm=round(dbh, 1), height_m=round(h, 1), crown_diameter_m=round(cd, 1), crown_base_height_m=round(cbh, 1),
                condition=cond, crown_transparency_pct=max(5, transp), setting=setting, place=place,
                lon=round(lon + rng.normal(0, 0.004), 5), lat=round(lat + rng.normal(0, 0.003), 5)))
    order = rng.permutation(len(rows))
    return [dict(tree_id=f"NHV-{i + 1:03d}", **rows[j]) for i, j in enumerate(order)]


def specimens(rows):
    """For each species and size class, the healthy tree closest to the class's median DBH."""
    out = []
    for code in SPECIES:
        for stage, (med, _) in STAGES.items():
            def score(r):
                return (r["setting"] != SPECIMEN_SETTING[code], r["setting"] == "forest",
                        CONDITIONS.index(r["condition"]) > 1, abs(math.log(r["dbh_cm"] / med)))
            pool = [r for r in rows if r["species_code"] == code and r["size_class"] == stage]
            out.append(dict(min(pool, key=score), specimen=f"{code}-{stage}"))
    return out


def main():
    rows = simulate()
    out = ROOT / "results"
    with open(out / "survey.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    feats = [dict(type="Feature", geometry=dict(type="Point", coordinates=[r["lon"], r["lat"]]),
                  properties={k: v for k, v in r.items() if k not in ("lon", "lat")}) for r in rows]
    (out / "survey.geojson").write_text(json.dumps(dict(
        type="FeatureCollection", description="SIMULATED tree inventory; these trees do not exist", features=feats)) + "\n")
    (out / "specimens.json").write_text(json.dumps(specimens(rows), indent=1) + "\n")


if __name__ == "__main__":
    main()
