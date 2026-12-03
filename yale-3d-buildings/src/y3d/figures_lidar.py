"""Figure for the lidar methods page: Kroon Hall, where the state's building class is incomplete.
-> figures/lidar_kroon.png and results/lidar.json (point counts by class for the whole box)."""
import json

import geopandas as gpd
import laspy
import matplotlib
import numpy as np
import rasterio
import shapely
from pyproj import Transformer

from .config import CRS_CT, CRS_M, FT, RAW, RESULTS, ROOT, WORK

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

LID = WORK / "lidar"
INK, MUTED = "#191919", "#666666"
GROUPS = [("ground (2)", (2,), "#b5b5b5"), ("building (6)", (6,), "#257de0"),
          ("vegetation (3–5)", (3, 4, 5), "#00b894"), ("unclassified (1)", (1,), "#f47230")]
NAMES = {1: "unclassified", 2: "ground", 3: "low vegetation", 4: "medium vegetation", 5: "high vegetation",
         6: "building", 9: "water", 17: "bridge deck", 20: "ignored ground"}


def counts():
    d = json.loads((LID / "tile_stats.json").read_text())
    tot = {}
    for v in d.values():
        for c, x in v["class_counts"].items():
            tot[int(c)] = tot.get(int(c), 0) + x
    n = sum(tot.values())
    with rasterio.open(LID / "dem.tif") as src:
        area = src.width * src.height * abs(src.transform.a * src.transform.e)
    out = {"tiles": len(d), "points": n, "area_km2": round(area / 1e6, 2), "points_per_m2": round(n / area, 1),
           "classes": [{"code": c, "name": NAMES.get(c, str(c)), "points": x, "share": round(x / n, 4)}
                       for c, x in sorted(tot.items())]}
    (RESULTS / "lidar.json").write_text(json.dumps(out, indent=1))
    return out


def kroon():
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.titlesize": 10,
                         "axes.titleweight": "bold", "axes.titlecolor": INK, "figure.dpi": 150})
    y = gpd.read_parquet(WORK / "footprints" / "yale.parquet")
    ct = gpd.read_parquet(WORK / "footprints" / "ct.parquet")
    g = y[y.name == "Kroon Hall"].geometry.iloc[0]
    cts = ct[ct.intersects(g)]
    x0, y0, x1, y1 = g.buffer(22).bounds
    fwd = Transformer.from_crs(CRS_M, CRS_CT, always_xy=True)
    inv = Transformer.from_crs(CRS_CT, CRS_M, always_xy=True)
    cx, cy = fwd.transform(g.centroid.x, g.centroid.y)
    parts = []
    for f in sorted((RAW / "lidar" / "laz").glob("*.laz")):
        with laspy.open(f) as r:
            h = r.header
        if h.mins[0] - 400 <= cx <= h.maxs[0] + 400 and h.mins[1] - 400 <= cy <= h.maxs[1] + 400:
            las = laspy.read(f)
            lx, ly = np.asarray(las.x), np.asarray(las.y)
            m = (np.abs(lx - cx) < 400) & (np.abs(ly - cy) < 400)
            px, py = inv.transform(lx[m], ly[m])
            parts.append((px, py, np.asarray(las.z)[m] * FT, np.asarray(las.classification)[m]))
    X, Y, Z, C = (np.concatenate([p[i] for p in parts]) for i in range(4))
    box = (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1) & (C != 7) & (C != 18)
    X, Y, Z, C = X[box], Y[box], Z[box], C[box]
    with rasterio.open(LID / "dem.tif") as src:
        r, c = src.index(g.centroid.x, g.centroid.y)
        ground = float(np.nanmin(src.read(1)[r - 60:r + 60, c - 60:c + 60]))
    inside = shapely.contains_xy(g, X, Y)
    stats = {int(k): int(((C == k) & inside & (Z - ground > 2.5)).sum()) for k in np.unique(C)}
    print("Kroon roof-height points inside Yale footprint by class:", stats)

    fig, ax = plt.subplots(2, 2, figsize=(11, 8.2), layout="constrained")
    a = ax[0, 0]
    for label, codes, col in GROUPS:
        k = np.isin(C, codes)
        a.scatter(X[k][::3], Y[k][::3], s=0.6, color=col, lw=0, rasterized=True)
        a.scatter([], [], s=28, color=col, label=label)
    a.legend(loc="lower left", frameon=True, framealpha=0.95, edgecolor="#dddddd", fontsize=8, title="lidar class")
    a.set_title("1. Lidar points as classified by the state", loc="left")
    for a_, f, t in ((ax[0, 1], "dsm_bldg.tif", "2. Building-class surface, state footprint"),
                     (ax[1, 0], "dsm_yale.tif", "3. With reclassified roof points, Yale footprint")):
        with rasterio.open(LID / f) as src:
            win = rasterio.windows.from_bounds(x0, y0, x1, y1, src.transform)
            d = src.read(1, window=win).astype(float)
        d[d < -9000] = np.nan
        im = a_.imshow(d - ground, extent=(x0, x1, y0, y1), cmap="Blues", vmin=0, vmax=22)
        a_.set_title(t, loc="left")
        cb = fig.colorbar(im, ax=a_, fraction=0.035, pad=0.02)
        cb.set_label("height above ground (m)", color=MUTED)
        cb.outline.set_visible(False)
    cts.boundary.plot(ax=ax[0, 1], color=INK, linewidth=1.6)
    gpd.GeoSeries([g]).boundary.plot(ax=ax[1, 0], color=INK, linewidth=1.6)
    # cross-section: a 3 m wide strip across the short axis of the building
    rect = np.asarray(g.minimum_rotated_rectangle.exterior.coords)[:4]
    e1, e2 = rect[1] - rect[0], rect[3] - rect[0]
    if np.hypot(*e1) < np.hypot(*e2):
        e1, e2 = e2, e1
    u, v = e1 / np.hypot(*e1), e2 / np.hypot(*e2)
    cen = np.array([g.centroid.x, g.centroid.y]) + u * 0.18 * np.hypot(*e1)
    P = np.column_stack([X, Y]) - cen
    along, across = P @ u, P @ v
    strip = (np.abs(along) < 1.5) & (np.abs(across) < np.hypot(*e2) / 2 + 14)
    for a_ in (ax[0, 0], ax[0, 1], ax[1, 0]):
        p0, p1 = cen - v * (np.hypot(*e2) / 2 + 14), cen + v * (np.hypot(*e2) / 2 + 14)
        a_.plot([p0[0], p1[0]], [p0[1], p1[1]], color=INK, lw=0.9, ls=(0, (4, 3)))
        a_.set_xlim(x0, x1)
        a_.set_ylim(y0, y1)
        a_.set_aspect("equal")
        a_.set_xticks([])
        a_.set_yticks([])
        a_.set_xlabel("")
        a_.set_ylabel("")
    a = ax[1, 1]
    for label, codes, col in GROUPS:
        k = strip & np.isin(C, codes)
        a.scatter(across[k], Z[k] - ground, s=5, color=col, lw=0)
    a.set_title("4. Cross-section along the dashed line", loc="left")
    a.set_xlabel("distance across the building (m)", color=MUTED)
    a.set_ylabel("height above ground (m)", color=MUTED)
    a.set_aspect("equal")
    a.grid(color="#e6e6e6", lw=0.6)
    a.set_axisbelow(True)
    for s in ("top", "right"):
        a.spines[s].set_visible(False)
    fig.suptitle("Kroon Hall: part of the roof is classified as vegetation, so the state footprint misses it",
                 x=0.01, ha="left", fontsize=11, fontweight="bold", color=INK)
    fig.savefig(ROOT / "figures" / "lidar_kroon.png", bbox_inches="tight")


if __name__ == "__main__":
    print(counts())
    kroon()
