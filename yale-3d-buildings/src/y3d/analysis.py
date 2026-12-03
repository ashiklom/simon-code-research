"""Quantitative comparison of footprint sources and 3D models -> results/*.json, figures/*.png"""
import json

import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd
import rasterio
from rasterio import features
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from scipy import ndimage
from shapely.ops import unary_union

from . import mesh
from .config import CRS_M, RESULTS, ROOT, WORK
from .models import MODELS

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

FP, LID, MOD = WORK / "footprints", WORK / "lidar", WORK / "models"
FIG = ROOT / "figures"
SRC = {"ct": "CT GIS Office 2023", "yale": "Yale_Buildings", "ms": "Microsoft ML", "overture": "Overture",
       "osm": "OpenStreetMap", "usa": "USA Structures", "nh3d": "New Haven roof segments"}
BLUE, INK, MUTED, GRID = "#257de0", "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": "#bbbbbb",
                     "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.titlesize": 10,
                     "axes.titleweight": "bold", "axes.titlecolor": INK, "figure.dpi": 150})


def load(k):
    return gpd.read_parquet(FP / f"{k}.parquet")


def footprint_comparison():
    """Counts, areas, and agreement of every source with the CT footprints and with Yale's."""
    g = {k: load(k) for k in SRC}
    b = load("buildings")
    yale_ct = b[b.is_yale]
    yale_zone = unary_union(g["yale"].geometry.buffer(1).values)
    rows = []
    for k, d in g.items():
        u = unary_union(d.geometry.values)
        r = {"source": k, "title": SRC[k], "polygons": len(d), "total_area_m2": round(float(d.area.sum())),
             "median_area_m2": round(float(d.area.median()), 1),
             "vertices_per_polygon": round(float(d.geometry.count_coordinates().mean()), 1),
             "with_height": int(d.height_m.notna().sum()),
             "with_name": int(d.name.notna().sum()) if "name" in d else 0}
        for ref_name, ref in (("ct", g["ct"]), ("yale", g["yale"])):
            ru = unary_union(ref.geometry.values)
            inter = u.intersection(ru).area
            r[f"area_iou_vs_{ref_name}"] = round(inter / u.union(ru).area, 3) if ref_name == "ct" else None
            r[f"covers_{ref_name}_area"] = round(inter / ru.area, 3)
            # how many polygons of this source represent each reference building?
            j = gpd.overlay(ref[["sid", "geometry"]].rename(columns={"sid": "r"}),
                            d[["sid", "geometry"]].rename(columns={"sid": "s"}), how="intersection",
                            keep_geom_type=True)
            j["a"] = j.area
            j = j[j.a >= 10]
            n = j.groupby("r").size().reindex(ref.sid, fill_value=0)
            r[f"{ref_name}_unmatched"] = int((n == 0).sum())
            r[f"{ref_name}_one_to_one"] = int((n == 1).sum())
            r[f"{ref_name}_split"] = int((n > 1).sum())
            # best-match IoU per reference building
            best = j.sort_values("a", ascending=False).drop_duplicates("r").merge(
                ref[["sid", "area_m2"]], left_on="r", right_on="sid").merge(
                d[["sid", "area_m2"]], left_on="s", right_on="sid", suffixes=("_r", "_s"))
            iou = best.a / (best.area_m2_r + best.area_m2_s - best.a)
            r[f"{ref_name}_median_best_iou"] = round(float(iou.median()), 3)
        r["polygons_in_yale_zone"] = int(d.geometry.intersects(yale_zone).sum())
        rows.append(r)
    df = pd.DataFrame(rows)
    out = {"sources": df.to_dict("records"),
           "canonical": {"buildings": len(b), "yale_buildings": int(b.is_yale.sum()),
                         "yale_facilities_in_layer": len(g["yale"]),
                         "ct_buildings_holding_2plus_yale_facilities": int((b.n_yale_facilities >= 2).sum()),
                         "max_yale_facilities_in_one_ct_polygon": int(b.n_yale_facilities.max()),
                         "named": int(b.name.notna().sum())}}
    (RESULTS / "footprints.json").write_text(json.dumps(out, indent=1))
    print(df[["source", "polygons", "with_height", "area_iou_vs_ct", "covers_yale_area", "yale_one_to_one",
              "yale_split", "yale_unmatched"]].to_string())
    return g, b


def height_comparison(g):
    """Each source's own height attribute against the lidar height inside the same polygon."""
    rows, pts = [], {}
    for k in ("ms", "overture", "osm", "usa", "nh3d"):
        d = g[k].merge(pd.read_parquet(LID / f"stats_{k}.parquet"), on="sid")
        ref = "h_p90" if k == "nh3d" else "h_p70"
        d = d[d.height_m.notna() & d[ref].notna() & (d.n_pts >= 50) & (d.lidar_cover >= 0.5)]
        e = d.height_m - d[ref]
        rows.append({"source": k, "title": SRC[k], "n": len(d), "lidar_ref": ref,
                     "bias_m": round(float(e.mean()), 2), "median_error_m": round(float(e.median()), 2),
                     "mae_m": round(float(e.abs().mean()), 2), "rmse_m": round(float(np.sqrt((e ** 2).mean())), 2),
                     "r": round(float(np.corrcoef(d.height_m, d[ref])[0, 1]), 3),
                     "within_2m": round(float((e.abs() <= 2).mean()), 3),
                     "tall_n": int((d[ref] >= 20).sum()),
                     "tall_bias_m": round(float(e[d[ref] >= 20].mean()), 2) if (d[ref] >= 20).any() else None})
        pts[k] = (d[ref].values, d.height_m.values)
    (RESULTS / "heights.json").write_text(json.dumps(rows, indent=1))
    print(pd.DataFrame(rows).to_string())
    fig, axes = plt.subplots(1, 5, figsize=(13, 2.9), sharex=True, sharey=True)
    for ax, r in zip(axes, rows):
        x, y = pts[r["source"]]
        ax.plot([0, 80], [0, 80], color="#bbbbbb", lw=1, zorder=1)
        ax.scatter(x, y, s=5, color=BLUE, alpha=0.35, lw=0, zorder=2)
        ax.set_title(r["title"], loc="left")
        ax.text(0.03, 0.97, f"n = {r['n']:,}\nbias {r['bias_m']:+.1f} m\nRMSE {r['rmse_m']:.1f} m",
                transform=ax.transAxes, va="top", color=INK, fontsize=8)
        ax.set_xlim(0, 80)
        ax.set_ylim(0, 80)
        ax.set_aspect("equal")
        ax.grid(color=GRID, lw=0.6)
        ax.set_xlabel("2023 lidar height (m)")
    axes[0].set_ylabel("height in source (m)")
    fig.suptitle("Source height attribute vs lidar height in the same footprint (grey line = equal)", x=0.01,
                 ha="left", fontsize=10, color=INK)
    fig.tight_layout()
    fig.savefig(FIG / "heights_scatter.png", bbox_inches="tight")
    plt.close(fig)


def raster_model(model, shape, x0, y1, res):
    """Top-surface height raster of a model in the local frame (max z per cell)."""
    d = np.load(MOD / f"{model}.npz")
    V, N, F = d["V"], d["N"], d["F"]
    f = pd.read_parquet(MOD / f"{model}.parquet")
    ok_feat = ~f["height_missing"].values
    T = V[F]
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ln = np.linalg.norm(n, axis=1)
    up = (n[:, 2] / np.where(ln > 0, ln, 1) > 0.05) & ok_feat[d["FID"][F[:, 0]]]
    T = T[up]
    out = np.full(shape, np.nan, np.float32)
    cx = (T[:, :, 0] - x0) / res
    cy = (y1 - T[:, :, 1]) / res
    c0 = np.clip(np.floor(cx.min(1)).astype(int), 0, shape[1] - 1)
    c1 = np.clip(np.ceil(cx.max(1)).astype(int), 0, shape[1] - 1)
    r0 = np.clip(np.floor(cy.min(1)).astype(int), 0, shape[0] - 1)
    r1 = np.clip(np.ceil(cy.max(1)).astype(int), 0, shape[0] - 1)
    for i in range(len(T)):
        cols = np.arange(c0[i], c1[i] + 1) + 0.5
        rows = np.arange(r0[i], r1[i] + 1) + 0.5
        px, py = np.meshgrid(cols, rows)
        ax_, ay_, bx, by, cx_, cy_ = cx[i, 0], cy[i, 0], cx[i, 1], cy[i, 1], cx[i, 2], cy[i, 2]
        den = (by - cy_) * (ax_ - cx_) + (cx_ - bx) * (ay_ - cy_)
        if abs(den) < 1e-12:
            continue
        w0 = ((by - cy_) * (px - cx_) + (cx_ - bx) * (py - cy_)) / den
        w1 = ((cy_ - ay_) * (px - cx_) + (ax_ - cx_) * (py - cy_)) / den
        w2 = 1 - w0 - w1
        m = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not m.any():
            continue
        z = w0 * T[i, 0, 2] + w1 * T[i, 1, 2] + w2 * T[i, 2, 2]
        sub = out[r0[i]:r1[i] + 1, c0[i]:c1[i] + 1]
        sub[m] = np.fmax(sub[m], z[m])
    return out


def model_fidelity(b):
    """Every model's top surface against the lidar building surface, cell by cell (0.5 m),
    inside the CT footprints. Heights are above each building's ground, as in the models."""
    res = 0.5
    loc = mesh.to_local(b.geometry.values)
    xs0, ys0, xs1, ys1 = gpd.GeoSeries(loc).total_bounds
    x0, y1 = np.floor(xs0) - 5, np.ceil(ys1) + 5
    w, h = int((np.ceil(xs1) + 5 - x0) / res), int((y1 - (np.floor(ys0) - 5)) / res)
    tr = from_origin(x0, y1, res, res)
    with rasterio.open(LID / "dsm_bldg.tif") as src:
        dsm = np.full((h, w), np.nan, np.float32)
        reproject(rasterio.band(src, 1), dsm, dst_transform=tr, dst_crs=mesh.LOCAL, src_nodata=-9999,
                  dst_nodata=np.nan, resampling=Resampling.nearest)
    st = pd.read_parquet(LID / "stats_ct.parquet").set_index("sid")
    ids = features.rasterize(((geom, i + 1) for i, geom in enumerate(loc)), out_shape=(h, w), transform=tr,
                             fill=0, dtype="int32")
    # stay 1 m inside the outline: edge cells mix roof and wall returns
    inner = ndimage.binary_erosion(ids > 0, iterations=2)
    ground = np.full(len(b) + 1, np.nan)
    ground[1:] = st.loc[b.sid, "ground_m"].values
    truth = dsm - ground[ids]
    yale = np.zeros(len(b) + 1, bool)
    yale[1:] = b.is_yale.values
    # Second reference, for Yale buildings: inside Yale's own footprints, against the Yale roof-point
    # raster (building class plus roof points the state classification missed, e.g. Kroon Hall).
    yf = load("yale")
    yloc = mesh.to_local(yf.geometry.values)
    with rasterio.open(LID / "dsm_yale.tif") as src:
        dsm_y = np.full((h, w), np.nan, np.float32)
        reproject(rasterio.band(src, 1), dsm_y, dst_transform=tr, dst_crs=mesh.LOCAL, src_nodata=-9999,
                  dst_nodata=np.nan, resampling=Resampling.nearest)
    ids_y = features.rasterize(((geom, i + 1) for i, geom in enumerate(yloc)), out_shape=(h, w), transform=tr,
                               fill=0, dtype="int32")
    inner_y = ndimage.binary_erosion(ids_y > 0, iterations=2)
    ground_y = np.full(len(yf) + 1, np.nan)
    ground_y[1:] = pd.read_parquet(LID / "stats_yale.parquet").set_index("sid").loc[yf.sid, "ground_m"].values
    truth_y = dsm_y - ground_y[ids_y]
    rows = []
    for model in MODELS:
        if not (MOD / f"{model}.npz").exists():
            continue
        top = raster_model(model, (h, w), x0, y1, res)
        r = {"model": model, "title": MODELS[model]}
        for name, dom, tru, lab, nlab in (
                ("all", inner & np.isfinite(truth), truth, ids, len(b)),
                ("yale", inner & np.isfinite(truth) & yale[ids], truth, ids, len(b)),
                ("yfp", inner_y & np.isfinite(truth_y), truth_y, ids_y, len(yf))):
            if model.endswith("-dsm") and name == "all":
                continue
            m = dom & np.isfinite(top)
            e = (top - tru)[m]
            # per-building MAE: the area-weighted numbers are dominated by a few very large footprints
            cnt = np.bincount(lab[m], minlength=nlab + 1)
            per = np.bincount(lab[m], weights=np.abs(e), minlength=nlab + 1)[cnt >= 40] / cnt[cnt >= 40]
            r.update({f"{name}_coverage": round(float(m.sum() / dom.sum()), 3),
                      f"{name}_buildings": int((cnt >= 40).sum()),
                      f"{name}_median_bldg_mae_m": round(float(np.median(per)), 2),
                      f"{name}_p90_bldg_mae_m": round(float(np.percentile(per, 90)), 2),
                      f"{name}_bias_m": round(float(e.mean()), 2),
                      f"{name}_mae_m": round(float(np.abs(e).mean()), 2),
                      f"{name}_rmse_m": round(float(np.sqrt((e ** 2).mean())), 2),
                      f"{name}_p90_abs_m": round(float(np.percentile(np.abs(e), 90)), 2)})
        f = pd.read_parquet(MOD / f"{model}.parquet")
        r.update(features=len(f), triangles=int(f.n_tri.sum()), volume_Mm3=round(float(f.volume_m3.sum()) / 1e6, 3))
        rows.append(r)
        print(r)
    (RESULTS / "models.json").write_text(json.dumps(rows, indent=1))
    df = pd.DataFrame(rows).sort_values("yfp_median_bldg_mae_m")
    fig, ax = plt.subplots(figsize=(8.8, 5.2))
    y = np.arange(len(df))
    ax.barh(y, df.yfp_median_bldg_mae_m, height=0.62, color=BLUE)
    for yi, v, a, c in zip(y, df.yfp_median_bldg_mae_m, df.yfp_mae_m, df.yfp_coverage):
        ax.text(v + 0.08, yi, f"{v:.1f} m   (area-weighted {a:.1f} m; covers {c:.0%} of roof area)", va="center",
                color=INK, fontsize=8)
    ax.set_yticks(y, df.title)
    ax.invert_yaxis()
    ax.set_xlim(0, df.yfp_median_bldg_mae_m.max() * 2.3)
    ax.set_xlabel("median per-building mean absolute roof-height error vs 2023 lidar (m), inside Yale's footprints")
    ax.grid(axis="x", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", colors=INK, length=0)
    ax.set_title("How closely each model's roof surface follows the lidar", loc="left")
    fig.tight_layout()
    fig.savefig(FIG / "model_error.png", bbox_inches="tight")
    plt.close(fig)


def examples(g, b):
    """Well-known buildings: height in every source vs lidar."""
    names = ["Kline Tower", "Sterling Mem Library", "Payne Whitney Gym", "Beinecke Library",
             "Harkness Hall", "Becton Center", "Yale Art Gallery", "Woolsey Hall", "Ingalls Rink"]
    st = pd.read_parquet(LID / "stats_ct.parquet").set_index("sid")
    rf = pd.read_parquet(WORK / "roofer" / "attributes.parquet")
    rows = []
    for nm in names:
        m = b[b.name.fillna("").str.lower().str.contains(nm.lower().split()[0]) &
              b.name.fillna("").str.lower().str.contains(nm.lower().split()[-1])]
        if not len(m):
            continue
        row = m.sort_values("area_m2").iloc[-1]
        r = {"building": row["name"], "bldg_id": row.bldg_id, "lidar_p70_m": st.loc[row.sid, "h_p70"],
             "lidar_p99_m": st.loc[row.sid, "h_p99"],
             "roofer_max_m": float(rf.loc[row.bldg_id, "rf_h_roof_max"] - rf.loc[row.bldg_id, "rf_h_ground"]),
             "yale_facilities_in_footprint": int(row.n_yale_facilities)}
        for k in ("ms", "overture", "osm", "usa", "nh3d"):
            d = g[k]
            hit = d[d.intersects(row.geometry)].copy()
            hit["ov"] = hit.intersection(row.geometry).area
            hit = hit[hit.ov > 20]
            hh = hit.height_m.dropna()
            r[f"{k}_m"] = None if not len(hh) else round(float(hh.max()), 1)
            r[f"{k}_polygons"] = len(hit)
        rows.append({k: (round(v, 1) if isinstance(v, float) else v) for k, v in r.items()})
    (RESULTS / "examples.json").write_text(json.dumps(rows, indent=1))
    print(pd.DataFrame(rows).drop(columns="bldg_id").to_string())


def footprint_figure(g):
    """Same block of central campus drawn from each source."""
    from pyproj import Transformer
    cx, cy = Transformer.from_crs(4326, CRS_M, always_xy=True).transform(-72.9290, 41.3105)
    half = 260
    keys = ["ct", "yale", "nh3d", "ms", "overture", "osm", "usa"]
    fig, axes = plt.subplots(2, 4, figsize=(13, 6.8))
    for ax, k in zip(axes.ravel(), keys):
        d = g[k].cx[cx - half:cx + half, cy - half:cy + half]
        d.plot(ax=ax, facecolor="#cfe0f7", edgecolor=BLUE, linewidth=0.6)
        ax.set_xlim(cx - half, cx + half)
        ax.set_ylim(cy - half, cy + half)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        for s in ax.spines.values():
            s.set_visible(True)
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.set_title(f"{SRC[k]}  ({len(d)})", loc="left")
    axes.ravel()[-1].axis("off")
    axes.ravel()[-1].text(0, 0.9, "520 m × 520 m of central campus around\nCross Campus and Sterling Library.\nPolygon count in brackets.\nUTM 18N, north up.",
                          va="top", color=MUTED, transform=axes.ravel()[-1].transAxes)
    fig.suptitle("The same blocks in each footprint source", x=0.01, ha="left", fontsize=11, color=INK,
                 fontweight="bold")
    fig.tight_layout()
    fig.savefig(FIG / "footprints_compare.png", bbox_inches="tight")
    plt.close(fig)


def main():
    FIG.mkdir(exist_ok=True)
    RESULTS.mkdir(exist_ok=True)
    g, b = footprint_comparison()
    footprint_figure(g)
    height_comparison(g)
    examples(g, b)
    model_fidelity(b)


if __name__ == "__main__":
    main()
