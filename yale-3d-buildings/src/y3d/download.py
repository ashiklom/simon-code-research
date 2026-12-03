"""Download every source for the campus bbox into data/raw/<source>/."""
import csv
import re
import gzip
import io
import json
import sys
import time
import zipfile
from datetime import datetime, timezone

import requests

from .config import BBOX, RAW, RESULTS, SOURCES

S = requests.Session()
S.headers["User-Agent"] = "yale-3d-buildings-experiment"


def get(url, **kw):
    for i in range(5):
        try:
            r = S.get(url, timeout=120, **kw)
            if r.status_code == 200:
                return r
            print("  status", r.status_code, url[:100], file=sys.stderr)
        except requests.RequestException as e:
            print("  retry", e, file=sys.stderr)
        time.sleep(2 ** i)
    raise RuntimeError(f"failed: {url}")


def arcgis_query(layer_url, out, extra=None, page=1000):
    """Page through an ArcGIS FeatureServer layer for the bbox; save GeoJSON (EPSG:4326)."""
    params = {
        "geometry": ",".join(map(str, BBOX)), "geometryType": "esriGeometryEnvelope",
        "inSR": 4326, "spatialRel": "esriSpatialRelIntersects", "where": "1=1",
        "outFields": "*", "outSR": 4326, "f": "geojson", "resultRecordCount": page,
        "orderByFields": "OBJECTID",
    }
    params.update(extra or {})
    feats, offset = [], 0
    while True:
        params["resultOffset"] = offset
        d = get(layer_url + "/query", params=params).json()
        if "features" not in d:
            raise RuntimeError(str(d)[:300])
        feats += d["features"]
        if len(d["features"]) < page and not d.get("properties", {}).get("exceededTransferLimit") \
                and not d.get("exceededTransferLimit"):
            break
        if not d["features"]:
            break
        offset += len(d["features"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    print(f"{out.relative_to(RAW)}: {len(feats)} features")
    return len(feats)


def dl_arcgis(key):
    out = RAW / key / f"{key}.geojson"
    if not out.exists():
        arcgis_query(SOURCES[key]["url"], out)
    meta = get(SOURCES[key]["url"], params={"f": "json"}).json()
    (RAW / key / "layer.json").write_text(json.dumps(meta))


def dl_nh3d_multipatch():
    """The New Haven layer is multipatch: f=geojson gives 2D footprints only. Fetch true 3D
    geometry as Esri JSON with returnZ (rings with z) in the layer's native CRS."""
    out = RAW / "nh3d" / "nh3d_esri.json"
    if out.exists():
        return
    url = SOURCES["nh3d"]["url"]
    params = {
        "geometry": ",".join(map(str, BBOX)), "geometryType": "esriGeometryEnvelope",
        "inSR": 4326, "spatialRel": "esriSpatialRelIntersects", "where": "1=1",
        "outFields": "OBJECTID", "returnZ": "true", "f": "json", "resultRecordCount": 500,
        "orderByFields": "OBJECTID", "outSR": 6347,
    }
    feats, offset, sr = [], 0, None
    while True:
        params["resultOffset"] = offset
        d = get(url + "/query", params=params).json()
        if "features" not in d:
            raise RuntimeError(str(d)[:300])
        sr = d.get("spatialReference", sr)
        feats += d["features"]
        if not d["features"] or not d.get("exceededTransferLimit"):
            break
        offset += len(d["features"])
    out.write_text(json.dumps({"spatialReference": sr, "features": feats}))
    print("nh3d esri json:", len(feats), "sr", sr)


def dl_ms():
    out = RAW / "ms" / "ms.geojsonl"
    if out.exists():
        return
    links = get(SOURCES["ms"]["url"]).text
    rows = [r for r in csv.DictReader(io.StringIO(links))
            if r["QuadKey"] == SOURCES["ms"]["quadkey"] and r["Location"] == "UnitedStates"]
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with out.open("w") as f:
        for r in rows:
            raw = get(r["Url"]).content
            for line in gzip.open(io.BytesIO(raw), "rt"):
                feat = json.loads(line)
                xs = [p[0] for ring in feat["geometry"]["coordinates"] for p in ring]
                ys = [p[1] for ring in feat["geometry"]["coordinates"] for p in ring]
                if max(xs) >= BBOX[0] and min(xs) <= BBOX[2] and max(ys) >= BBOX[1] and min(ys) <= BBOX[3]:
                    f.write(json.dumps(feat) + "\n")
                    n += 1
    (RAW / "ms" / "links.json").write_text(json.dumps(rows))
    print("ms:", n, "features")


def dl_overture():
    import duckdb
    out = RAW / "overture"
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;")
    # Plain HTTPS (the bucket is public; avoids any ambient AWS credentials)
    host = "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com"
    prefix = SOURCES["overture"]["url"].split("/", 3)[3]
    for typ in ("building", "building_part"):
        dst = out / f"{typ}.parquet"
        if dst.exists():
            continue
        keys, token = [], None
        while True:
            p = {"list-type": 2, "prefix": f"{prefix}/type={typ}/"}
            if token:
                p["continuation-token"] = token
            xml = get(host + "/", params=p).text
            keys += re.findall(r"<Key>([^<]+\.parquet)</Key>", xml)
            m = re.search(r"<NextContinuationToken>([^<]+)<", xml)
            if not m:
                break
            token = m.group(1)
        files = "[" + ",".join(f"'{host}/{k}'" for k in keys) + "]"
        con.execute(f"""
            COPY (
              SELECT * REPLACE (ST_AsWKB(geometry) AS geometry)
              FROM read_parquet({files})
              WHERE bbox.xmax >= {BBOX[0]} AND bbox.xmin <= {BBOX[2]}
                AND bbox.ymax >= {BBOX[1]} AND bbox.ymin <= {BBOX[3]}
            ) TO '{dst}' (FORMAT PARQUET)""")
        print("overture", typ, con.execute(f"SELECT count(*) FROM '{dst}'").fetchone()[0])


def dl_osm():
    """Overpass is unreachable from the build session; use the main API in a 4x4 grid
    (the whole bbox exceeds the 50k-node limit)."""
    out = RAW / "osm"
    out.mkdir(parents=True, exist_ok=True)
    n = 4
    dx, dy = (BBOX[2] - BBOX[0]) / n, (BBOX[3] - BBOX[1]) / n
    for i in range(n):
        for j in range(n):
            dst = out / f"map_{i}_{j}.json"
            if dst.exists():
                continue
            b = (BBOX[0] + i * dx, BBOX[1] + j * dy, BBOX[0] + (i + 1) * dx, BBOX[1] + (j + 1) * dy)
            r = get(SOURCES["osm"]["url"] + ".json", params={"bbox": ",".join(f"{v:.6f}" for v in b)})
            dst.write_bytes(r.content)
            time.sleep(1)
    print("osm: 16 tiles")


def dl_lidar():
    out = RAW / "lidar"
    out.mkdir(parents=True, exist_ok=True)
    idx = out / "tile_index.geojson"
    if not idx.exists():
        arcgis_query(SOURCES["lidar"]["index"], idx)
    feats = json.loads(idx.read_text())["features"]
    tiles = sorted(f["properties"]["IndexTilesTable_Tile"] for f in feats)
    print("lidar tiles:", tiles)
    for t in tiles:
        for kind, url in (("laz", f"https://cteco.uconn.edu/download/LAZ/2023/tiles/{t}.zip"),
                          ("dem", f"https://cteco.uconn.edu/download/DEM/2023/tiles/{t}.zip")):
            d = out / kind
            d.mkdir(exist_ok=True)
            done = d / f"{t}.done"
            if done.exists():
                continue
            tmp = d / f"{t}.zip"
            with S.get(url, stream=True, timeout=600) as r:
                r.raise_for_status()
                with tmp.open("wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            with zipfile.ZipFile(tmp) as z:
                z.extractall(d)
            tmp.unlink()
            done.touch()
            print("  got", kind, t)


def dl_ct3d():
    """State 3D buildings: one 582 MB zip per delivery block (New Haven is in block 3)."""
    d = RAW / "ct3d"
    d.mkdir(parents=True, exist_ok=True)
    if (d / "done").exists():
        return
    tmp = d / "block3.zip"
    with S.get(SOURCES["ct3d"]["url"], stream=True, timeout=600) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    with zipfile.ZipFile(tmp) as z:
        z.extractall(d)
    tmp.unlink()
    (d / "done").touch()


def main(which=None):
    steps = {
        "ct": lambda: dl_arcgis("ct"), "ct2d": lambda: dl_arcgis("ct2d"),
        "yale": lambda: dl_arcgis("yale"), "usa": lambda: dl_arcgis("usa"),
        "nh3d": lambda: (dl_arcgis("nh3d"), dl_nh3d_multipatch()),
        "ms": dl_ms, "overture": dl_overture, "osm": dl_osm, "lidar": dl_lidar, "ct3d": dl_ct3d,
    }
    for k in (which or steps):
        print("==", k)
        steps[k]()
    RESULTS.mkdir(exist_ok=True)
    meta = {k: dict(v, downloaded=datetime.now(timezone.utc).strftime("%Y-%m-%d")) for k, v in SOURCES.items()}
    (RESULTS / "sources.json").write_text(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:] or None)
