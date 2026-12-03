"""Checks on pipeline outputs: stable IDs and attributes surviving into every model and format.
Data-dependent tests skip when the (git-ignored) pipeline outputs are absent."""
import json
import struct

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Polygon, box

from y3d import mesh
from y3d.config import SITE_DATA, WORK
from y3d.models import MODELS

FP, MOD = WORK / "footprints", WORK / "models"
need_data = pytest.mark.skipif(not (FP / "buildings.parquet").exists() or not (SITE_DATA / "manifest.json").exists(),
                               reason="pipeline outputs not built")


def test_extrude_volume():
    V, F = mesh.extrude(box(0, 0, 10, 4), 5.0)
    assert mesh.volume(V, F) == pytest.approx(200.0)
    assert V[:, 2].min() == 0 and V[:, 2].max() == 5


def test_extrude_with_courtyard():
    p = Polygon(box(0, 0, 10, 10).exterior.coords, [box(4, 4, 6, 6).exterior.coords])
    V, F = mesh.extrude(p, 3.0)
    assert mesh.volume(V, F) == pytest.approx(96 * 3.0)


def test_gable_volume_between_eave_and_ridge_blocks():
    p = box(0, 0, 20, 8)
    V, F = mesh.gable(p, 4.0, 8.0)
    assert 20 * 8 * 4 < mesh.volume(V, F) < 20 * 8 * 8
    assert V[:, 2].max() == pytest.approx(8.0)


@need_data
def test_building_ids_are_the_state_globalids():
    b = gpd.read_parquet(FP / "buildings.parquet")
    assert b.bldg_id.is_unique and b.bldg_id.notna().all()
    assert (b.fid.values == np.arange(len(b))).all()
    raw = gpd.read_file(next((WORK.parent / "raw" / "ct").glob("*.geojson")), columns=["GlobalID"])
    # multipart state polygons are split into parts, suffixed _1, _2, ...
    assert {i.split("_")[0] for i in b.bldg_id} <= {g.strip("{}").lower() for g in raw.GlobalID}
    assert b.bldg_id.str.contains("_").sum() < 10


@need_data
@pytest.mark.parametrize("model", list(MODELS))
def test_model_features_keep_ids_and_source_attributes(model):
    f = pd.read_parquet(MOD / f"{model}.parquet")
    b = gpd.read_parquet(FP / "buildings.parquet")
    assert (f.fid.values == np.arange(len(f))).all()
    assert set(f.bldg_id.dropna()) <= set(b.bldg_id)
    d = np.load(MOD / f"{model}.npz")
    assert d["FID"].max() < len(f)
    # every original column of the source footprints is still there, unchanged
    key = model.split("-")[0] if model.startswith(("ct-", "yale-")) else model
    src = gpd.read_parquet(FP / f"{key}.parquet")
    cols = [c for c in src.columns if c.startswith("src_")]
    assert cols and set(cols) <= set(f.columns)
    if model == "ct-3d":
        # the state 3D delivery has no attributes or ids of its own: each building carries the
        # columns of the state footprint it is matched to
        f = f[f.bldg_id.notna()].drop(columns="sid").rename(columns={"bldg_id": "sid"})
        assert len(f) > 3600
    m = f.merge(src[["sid"] + cols], on="sid", suffixes=("", "_orig"))
    assert len(m) == len(f)
    for c in cols:
        a, o = m[c], m[c + "_orig"]
        assert ((a == o) | (a.isna() & o.isna())).all(), c


def read_glb(p):
    b = p.read_bytes()
    n = struct.unpack("<I", b[12:16])[0]
    return json.loads(b[20:20 + n]), b[20 + n + 8:]


def table_column(g, binb, name):
    t = g["extensions"]["EXT_structural_metadata"]["propertyTables"][0]
    pr, k = t["properties"][name], t["count"]
    v = g["bufferViews"][pr["values"]]
    raw = binb[v["byteOffset"]:v["byteOffset"] + v["byteLength"]]
    if "stringOffsets" in pr:
        o = g["bufferViews"][pr["stringOffsets"]]
        offs = np.frombuffer(binb, np.uint32, k + 1, o["byteOffset"])
        return [raw[offs[i]:offs[i + 1]].decode() for i in range(k)]
    return np.frombuffer(raw, np.uint32 if name == "fid" else np.float32, k).tolist()


@need_data
@pytest.mark.parametrize("model", ["ct-lod1", "ct-lod22", "yale-lod22", "ms"])
def test_attributes_round_trip_through_formats(model):
    feat = json.loads((SITE_DATA / "features" / f"{model}.json").read_text())
    col = {c: i for i, c in enumerate(feat["columns"])}
    attrs = json.loads((SITE_DATA / "attributes.json").read_text())
    seen = set()
    # 3D Tiles 1.1: the property table inside every GLB tile
    for p in (SITE_DATA / "tiles3d" / model).glob("*.glb"):
        g, binb = read_glb(p)
        fids, ids = table_column(g, binb, "fid"), table_column(g, binb, "bldg_id")
        names = table_column(g, binb, "name")
        for fid, bid, nm in zip(fids, ids, names):
            row = feat["rows"][fid]
            assert (row[col["bldg_id"]] or "") == bid
            assert (row[col["name"]] or "") == nm
            assert not bid or bid in attrs
            seen.add(fid)
    f = pd.read_parquet(MOD / f"{model}.parquet")
    assert seen >= set(f.fid[f.n_tri > 0])
    # GeoJSON (and the vector tiles cut from it)
    gj = json.loads((SITE_DATA / "geojson" / f"{model}.geojson").read_text())
    for ft in gj["features"]:
        pr = ft["properties"]
        assert feat["rows"][pr["fid"]][col["bldg_id"]] == pr["bldg_id"]


@need_data
def test_user_attribute_csv_columns():
    cols = (WORK.parent.parent / "yale_attributes.csv").read_text().splitlines()[0]
    assert cols == "yale_facid,bldg_id,attribute,value"
