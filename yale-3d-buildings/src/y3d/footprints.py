"""Normalise every footprint source to EPSG:6347 GeoParquet and build the canonical
building table (CT 2023 footprints + joined names/attributes)."""
import json
import re

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, Polygon, box, shape
from shapely.ops import polygonize, unary_union

from .config import BBOX, CRS_M, FT, RAW, WORK

OUT = WORK / "footprints"
STD = ["sid", "name", "height_m", "height_from", "geometry"]


def _finish(gdf, key):
    """Common tail: reproject, fix geometry, keep polygons, clip to bbox-intersecting, save."""
    gdf = gdf.to_crs(CRS_M)
    gdf["geometry"] = shapely.make_valid(gdf.geometry.values)
    gdf = gdf.explode(index_parts=False)
    gdf = gdf[gdf.geom_type == "Polygon"].reset_index(drop=True)
    # Multi-part originals: keep the parts but make ids unique
    dup = gdf.groupby("sid").cumcount()
    gdf["sid"] = np.where(dup > 0, gdf["sid"].astype(str) + "_" + dup.astype(int).astype(str), gdf["sid"].astype(str))
    bb = gpd.GeoSeries([box(*BBOX)], crs=4326).to_crs(CRS_M).iloc[0]
    gdf = gdf[gdf.intersects(bb) & (gdf.area > 1)].reset_index(drop=True)
    gdf["area_m2"] = gdf.area.round(2)
    OUT.mkdir(parents=True, exist_ok=True)
    gdf.to_parquet(OUT / f"{key}.parquet")
    nh = int(gdf["height_m"].notna().sum())
    print(f"{key}: {len(gdf)} polygons, {nh} with a source height")
    return gdf


def _prefix(gdf):
    return gdf.rename(columns={c: f"src_{c}" for c in gdf.columns if c != "geometry"})


def load_ct():
    g = _prefix(gpd.read_file(RAW / "ct" / "ct.geojson"))
    g2 = pd.DataFrame(gpd.read_file(RAW / "ct2d" / "ct2d.geojson").drop(columns="geometry"))
    g2 = g2[["OBJECTID_1", "Municipality", "County", "PlanningRegion"]].drop_duplicates("OBJECTID_1")
    g = g.merge(g2.rename(columns={"OBJECTID_1": "src_OBJECTID", "Municipality": "src_Municipality",
                                   "County": "src_County", "PlanningRegion": "src_PlanningRegion"}),
                on="src_OBJECTID", how="left")
    g["sid"] = g["src_GlobalID"]
    g["name"] = None
    g["height_m"] = np.nan  # the state layer has no height attribute
    g["height_from"] = None
    return _finish(g, "ct")


def load_yale():
    g = _prefix(gpd.read_file(RAW / "yale" / "yale.geojson"))
    g["sid"] = "yale" + g["src_ObjectId"].astype(str)
    g["name"] = g["src_BldgName"].str.title()
    g["height_m"] = np.nan
    g["height_from"] = None
    return _finish(g, "yale")


def load_usa():
    g = _prefix(gpd.read_file(RAW / "usa" / "usa.geojson"))
    g["sid"] = g["src_UUID"]
    g["name"] = None
    h = pd.to_numeric(g["src_HEIGHT"], errors="coerce")
    g["height_m"] = h.where(h > 0)
    g["height_from"] = np.where(g["height_m"].notna(), "HEIGHT (" + g["src_SOURCE"].fillna("?") + ")", None)
    return _finish(g, "usa")


def load_ms():
    rows = [json.loads(l) for l in open(RAW / "ms" / "ms.geojsonl")]
    g = gpd.GeoDataFrame(
        {"src_height": [r["properties"]["height"] for r in rows],
         "src_confidence": [r["properties"]["confidence"] for r in rows]},
        geometry=[shape(r["geometry"]) for r in rows], crs=4326)
    c = g.geometry.centroid
    g["sid"] = [f"ms_{x:.6f}_{y:.6f}" for x, y in zip(c.x, c.y)]  # MS has no ids
    g["name"] = None
    g["height_m"] = g["src_height"].where(g["src_height"] > 0)
    g["height_from"] = np.where(g["height_m"].notna(), "height (ML estimate)", None)
    return _finish(g, "ms")


def load_overture():
    df = pd.read_parquet(RAW / "overture" / "building.parquet")
    g = gpd.GeoDataFrame({
        "src_id": df["id"],
        "src_name": df["names"].map(lambda n: n.get("primary") if isinstance(n, dict) else None),
        "src_dataset": df["sources"].map(lambda s: s[0]["dataset"] if s is not None and len(s) else None),
        "src_record_id": df["sources"].map(lambda s: s[0]["record_id"] if s is not None and len(s) else None),
        "src_height_dataset": df["sources"].map(
            lambda s: next((x["dataset"] for x in s if x["property"] and "height" in x["property"]), None)
            if s is not None else None),
        **{f"src_{c}": df[c] for c in ["height", "min_height", "num_floors", "subtype", "class",
                                        "roof_shape", "roof_height", "roof_direction", "roof_material",
                                        "facade_material", "has_parts", "is_underground"]},
    }, geometry=shapely.from_wkb(df["geometry"].values), crs=4326)
    g = g[g["src_is_underground"] != True]  # noqa: E712
    g["sid"] = g["src_id"]
    g["name"] = g["src_name"]
    g["height_m"] = g["src_height"]
    g["height_from"] = np.where(g["src_height"].notna(), "height", None)
    lv = g["height_m"].isna() & g["src_num_floors"].notna()
    g.loc[lv, "height_m"] = g.loc[lv, "src_num_floors"] * 3.0
    g.loc[lv, "height_from"] = "num_floors x 3 m"
    return _finish(g, "overture")


def _num(s):
    m = re.match(r"\s*([0-9.]+)\s*(m|ft|')?", str(s))
    if not m:
        return np.nan
    v = float(m.group(1))
    return v * 0.3048 if m.group(2) in ("ft", "'") else v


def load_osm():
    nodes, ways, rels = {}, {}, {}
    for p in sorted((RAW / "osm").glob("map_*.json")):
        for e in json.loads(p.read_text())["elements"]:
            {"node": nodes, "way": ways, "relation": rels}[e["type"]][e["id"]] = e

    def ring(w):
        try:
            return [(nodes[n]["lon"], nodes[n]["lat"]) for n in ways[w]["nodes"]]
        except KeyError:
            return None

    recs = []
    for w in ways.values():
        t = w.get("tags", {})
        if ("building" in t or "building:part" in t) and len(w["nodes"]) >= 4 and w["nodes"][0] == w["nodes"][-1]:
            r = ring(w["id"])
            if r:
                recs.append((f"way/{w['id']}", t, Polygon(r)))
    for r in rels.values():
        t = r.get("tags", {})
        if t.get("type") == "multipolygon" and ("building" in t or "building:part" in t):
            outer = [ring(m["ref"]) for m in r["members"] if m["type"] == "way" and m["role"] != "inner"]
            inner = [ring(m["ref"]) for m in r["members"] if m["type"] == "way" and m["role"] == "inner"]
            if any(x is None for x in outer + inner) or not outer:
                continue
            geom = unary_union(list(polygonize([LineString(x) for x in outer if len(x) > 1])))
            holes = list(polygonize([LineString(x) for x in inner if len(x) > 1]))
            if holes:
                geom = geom.difference(unary_union(holes))
            if not geom.is_empty:
                recs.append((f"relation/{r['id']}", t, geom))
    keys = ["name", "building", "building:part", "height", "building:levels", "roof:shape", "roof:levels",
            "roof:height", "min_height", "addr:housenumber", "addr:street", "operator", "amenity",
            "start_date", "architect", "wikidata", "wikipedia"]
    g = gpd.GeoDataFrame({f"src_{k}": [t.get(k) for _, t, _ in recs] for k in keys},
                         geometry=[x[2] for x in recs], crs=4326)
    g["src_tags"] = [json.dumps(t, ensure_ascii=False) for _, t, _ in recs]
    g["sid"] = [x[0] for x in recs]
    g["name"] = g["src_name"]
    g["height_m"] = g["src_height"].map(_num)
    g["height_from"] = np.where(g["height_m"].notna(), "height tag", None)
    lv = g["height_m"].isna() & g["src_building:levels"].notna()
    g.loc[lv, "height_m"] = g.loc[lv, "src_building:levels"].map(_num) * 3.0
    g.loc[lv, "height_from"] = "building:levels x 3 m"
    parts = g[g["src_building:part"].notna() & g["src_building"].isna()]
    _finish(parts.copy(), "osm_parts")
    return _finish(g[g["src_building"].notna()].copy(), "osm")


def load_nh3d():
    """City of New Haven roof segments. The REST service only returns each multipatch's 2D
    outline, so 3D shape is rebuilt later from BLDGHEIGHT / EAVEHEIGHT / ROOFFORM / ROOFDIR."""
    g = _prefix(gpd.read_file(RAW / "nh3d" / "nh3d.geojson"))
    g["sid"] = "nh" + g["src_OBJECTID"].astype(str)
    g["name"] = None
    g["height_m"] = pd.to_numeric(g["src_BLDGHEIGHT"], errors="coerce") * FT
    g["eave_m"] = pd.to_numeric(g["src_EAVEHEIGHT"], errors="coerce") * FT
    g["height_from"] = "BLDGHEIGHT (ft)"
    return _finish(g, "nh3d")


def best_overlap(a, b, cols, min_frac=0.3):
    """For each polygon in a, attributes of the polygon in b that covers most of it
    (if the overlap is at least min_frac of a's area, or of b's area)."""
    ix = gpd.overlay(a[["sid", "geometry"]].rename(columns={"sid": "a_sid"}),
                     b[["sid", "geometry"]].rename(columns={"sid": "b_sid"}), how="intersection",
                     keep_geom_type=True)
    ix["ov"] = ix.area
    ix = ix.merge(a[["sid", "area_m2"]].rename(columns={"sid": "a_sid", "area_m2": "a_area"}), on="a_sid")
    ix = ix.merge(b[["sid", "area_m2"]].rename(columns={"sid": "b_sid", "area_m2": "b_area"}), on="b_sid")
    ix = ix[(ix.ov / ix.a_area >= min_frac) | (ix.ov / ix.b_area >= 0.5)]
    ix = ix.sort_values("ov", ascending=False).drop_duplicates("a_sid")
    out = ix[["a_sid", "b_sid"]].merge(b[["sid"] + cols].rename(columns={"sid": "b_sid"}), on="b_sid")
    return out.set_index("a_sid")


def canonical(ct, yale, osm, overture, usa):
    """CT footprints + stable ids + joined names. Extra Yale attributes are merged later from
    data/yale_attributes.csv (see attributes.py) without touching geometry."""
    b = ct.sort_values("sid").reset_index(drop=True).copy()
    b["bldg_id"] = b["sid"]  # the state GlobalID: stable across republishing
    b["fid"] = np.arange(len(b))  # compact integer id used as the feature id inside tiles
    y = best_overlap(b, yale, ["src_BldgName", "src_Abbrev", "src_FacID", "src_BldgAddres", "src_Special",
                               "src_keywords", "src_Accessible"])
    b = b.join(y.rename(columns={"b_sid": "yale_sid", "src_BldgName": "yale_name", "src_Abbrev": "yale_abbrev",
                                 "src_FacID": "yale_facid", "src_BldgAddres": "yale_address",
                                 "src_Special": "yale_type", "src_keywords": "yale_keywords",
                                 "src_Accessible": "yale_accessible"}), on="sid")
    b["is_yale"] = b["yale_facid"].notna()
    # The state footprints often merge attached buildings into one polygon, so one CT building
    # can contain several Yale facilities: keep the full list as well as the primary match.
    ix = gpd.overlay(b[["sid", "geometry"]].rename(columns={"sid": "a_sid"}),
                     yale[["sid", "src_FacID", "src_BldgName", "src_Abbrev", "area_m2", "geometry"]],
                     how="intersection", keep_geom_type=True)
    ix["ov"] = ix.area
    ix = ix[(ix.ov / ix.area_m2 >= 0.5) | (ix.ov >= 150)].sort_values("ov", ascending=False)
    lists = ix.groupby("a_sid").apply(lambda d: json.dumps(
        [{"facid": None if pd.isna(f) else int(f), "name": str(n).title(), "abbrev": a}
         for f, n, a in zip(d.src_FacID, d.src_BldgName, d.src_Abbrev)]), include_groups=False)
    b["yale_facilities"] = b["sid"].map(lists)
    b["n_yale_facilities"] = b["sid"].map(ix.groupby("a_sid").size()).fillna(0).astype(int)
    b["is_yale"] = b["is_yale"] | (b["n_yale_facilities"] > 0)
    print("yale polygons matched to some CT building:", ix.sid.nunique(), "of", len(yale))
    o = best_overlap(b, osm, ["src_name", "src_building", "src_addr:housenumber", "src_addr:street",
                              "src_start_date", "src_architect", "src_wikidata"])
    b = b.join(o.rename(columns={"b_sid": "osm_id", "src_name": "osm_name", "src_building": "osm_building",
                                 "src_addr:housenumber": "osm_housenumber", "src_addr:street": "osm_street",
                                 "src_start_date": "osm_start_date", "src_architect": "osm_architect",
                                 "src_wikidata": "osm_wikidata"}), on="sid")
    u = best_overlap(b, usa, ["src_OCC_CLS", "src_PRIM_OCC", "src_PROP_ADDR"])
    b = b.join(u.rename(columns={"b_sid": "usa_uuid", "src_OCC_CLS": "usa_occ_cls",
                                 "src_PRIM_OCC": "usa_prim_occ", "src_PROP_ADDR": "usa_address"}), on="sid")
    yn = b["yale_name"].str.title()
    b["name"] = yn.fillna(b["osm_name"])
    b["address"] = b["yale_address"].str.title().fillna(
        (b["osm_housenumber"].fillna("") + " " + b["osm_street"].fillna("")).str.strip().replace("", None)
    ).fillna(b["usa_address"].str.title())
    b.to_parquet(OUT / "buildings.parquet")
    print(f"canonical: {len(b)} buildings, {int(b.is_yale.sum())} matched to Yale facilities "
          f"({b.loc[b.is_yale, 'yale_facid'].nunique()} FacIDs), {int(b.name.notna().sum())} named")
    return b


def main():
    ct, yale, usa, ms, ov, osm, nh = (load_ct(), load_yale(), load_usa(), load_ms(), load_overture(),
                                      load_osm(), load_nh3d())
    canonical(ct, yale, osm, ov, usa)


if __name__ == "__main__":
    main()
