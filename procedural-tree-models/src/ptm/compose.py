"""Turn a generator's raw mesh into the render-ready tree: scaled, shaded, and textured (native or shared).

Steps applied identically to every tool, so differences between tools come from the tools:
* wood normals are smoothed where the tool gave none;
* foliage normals are blended toward the crown surface, the usual trick that makes leaf cards light like a crown;
* a mild darkening toward the crown interior stands in for ambient occlusion.
"""
import json
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

ROOT = Path(__file__).resolve().parents[2]
SHARED = json.loads((ROOT / "src/ptm/shared_textures.json").read_text())
HABITS = json.loads((ROOT / "src/ptm/habits.json").read_text())
SIZE = {"juvenile": 0.62, "mid": 0.85, "mature": 1.0}


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def scale(a, sxz, sy):
    """Stretch every position and rebuild directions/sizes accordingly."""
    k = np.array([sxz, sy, sxz], np.float32)
    b = dict(a)
    for n in ("wood_pos", "leaf_pos", "card_o"):
        b[n] = a[n] * k
    d = a["card_d"] * a["card_s"] * k
    b["card_s"] = np.linalg.norm(d, axis=1, keepdims=True)
    b["card_d"] = unit(d)
    for n in ("wood_nrm", "leaf_nrm", "card_n"):
        if n in a:
            b[n] = unit(a[n] / k)
    return b


def weld_ids(pos):
    _, inv = np.unique(np.round(pos * 1e4).astype(np.int64), axis=0, return_inverse=True)
    return inv.reshape(-1)


def smooth_normals(pos, idx, ids=None):
    ids = weld_ids(pos) if ids is None else ids
    fn = np.cross(pos[idx[:, 1]] - pos[idx[:, 0]], pos[idx[:, 2]] - pos[idx[:, 0]])
    acc = np.zeros((ids.max() + 1, 3))
    for c in range(3):
        for k in range(3):
            acc[:, k] += np.bincount(ids[idx[:, c]], fn[:, k], len(acc))
    return unit(acc)[ids].astype(np.float32)


def components(pos, idx):
    """Label each triangle with the connected piece of wood it belongs to."""
    ids = weld_ids(pos)
    e = ids[idx]
    n = ids.max() + 1
    g = coo_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 2]])), (n, n))
    lab = connected_components(g, directed=False)[1]
    tl = lab[e[:, 0]]
    return np.unique(tl, return_inverse=True)[1]


def orient_outward(pos, idx, nrm, comp):
    """Flip components whose triangle winding disagrees with their outward side."""
    c = pos[idx].mean(1)
    fn = np.cross(pos[idx[:, 1]] - pos[idx[:, 0]], pos[idx[:, 2]] - pos[idx[:, 0]])
    if nrm is not None:
        s = (fn * nrm[idx].mean(1)).sum(1)
        flip = s < 0
    else:  # signed volume about each component's centroid: positive when wound outward
        n = comp.max() + 1
        w = np.bincount(comp, minlength=n)
        cen = np.stack([np.bincount(comp, c[:, k], n) / w for k in range(3)], 1)
        vol = np.bincount(comp, ((c - cen[comp]) * fn).sum(1), n)
        flip = (vol < 0)[comp]
    out = idx.copy()
    out[flip] = out[flip][:, [0, 2, 1]]
    return out


def tri_uv_gradients(pos, uv, idx):
    """Per-triangle |grad u|, |grad v| in 1/m, and triangle area."""
    p0, p1, p2 = (pos[idx[:, i]] for i in range(3))
    e1, e2 = p1 - p0, p2 - p0
    d1, d2 = uv[idx[:, 1]] - uv[idx[:, 0]], uv[idx[:, 2]] - uv[idx[:, 0]]
    a, b, c = (e1 * e1).sum(1), (e1 * e2).sum(1), (e2 * e2).sum(1)
    det = np.maximum(a * c - b * b, 1e-18)
    out = []
    for k in range(2):
        x, y = d1[:, k], d2[:, k]
        out.append(np.sqrt(np.maximum((c * x * x - 2 * b * x * y + a * y * y) / det, 0)))
    return out[0], out[1], np.sqrt(det) / 2


def cylinder_uv(pos, idx, comp):
    """UVs for tubes that came without any: angle about the piece's own axis, and distance along it.

    Vertices are split along the seam, so this returns new (pos source index, uv, idx).
    """
    c = pos[idx].mean(1)
    n = comp.max() + 1
    fn = np.cross(pos[idx[:, 1]] - pos[idx[:, 0]], pos[idx[:, 2]] - pos[idx[:, 0]])
    ar = np.linalg.norm(fn, axis=1)
    fu = fn / np.maximum(ar[:, None], 1e-12)
    # local axis: the direction most perpendicular to nearby face normals, from a smoothed normal covariance
    order = np.lexsort((c[:, 1], comp))
    cov = fu[:, :, None] * fu[:, None, :] * ar[:, None, None]
    blk = np.empty(len(idx), np.int64)
    pos_in = np.arange(len(idx)) - np.searchsorted(comp[order], comp[order])
    blk[order] = comp[order] * 100000 + pos_in // 40
    _, b = np.unique(blk, return_inverse=True)
    m = np.stack([np.bincount(b, cov[:, i, j]) for i in range(3) for j in range(3)], 1).reshape(-1, 3, 3)
    ax = np.linalg.eigh(m)[1][:, :, 0]
    w = np.bincount(b, ar) + 1e-12
    ctr = np.stack([np.bincount(b, c[:, k] * ar) / w for k in range(3)], 1)
    ax = ax * np.where((ax[:, 1:2] >= 0), 1, -1)
    A, C = ax[b], ctr[b]
    ref = np.where(np.abs(A[:, :1]) < 0.9, [[1.0, 0, 0]], [[0, 0, 1.0]])
    X = unit(np.cross(A, ref))
    Y = np.cross(A, X)
    P = pos[idx] - C[:, None]
    ang = np.arctan2((P * Y[:, None]).sum(2), (P * X[:, None]).sum(2)) / (2 * np.pi)
    ang -= np.round(ang - ang[:, :1])  # keep each triangle on one side of the seam
    v = (P * A[:, None]).sum(2) + (C * A).sum(1)[:, None]
    uv = np.stack([ang, v], 2).reshape(-1, 2)
    src = idx.reshape(-1)
    key = np.column_stack([src, np.round(uv * 1000).astype(np.int64)])
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    return src[first], uv[first].astype(np.float32), inv.reshape(-1, 3).astype(np.uint32)


def shared_bark_uv(pos, uv, idx, comp, tile):
    """Rescale each piece's own UVs so the shared bark keeps its real-world size and wraps a whole number of times."""
    gu, gv, ar = tri_uv_gradients(pos, uv, idx)
    n = comp.max() + 1
    w = np.bincount(comp, ar, n) + 1e-12
    gu, gv = np.bincount(comp, gu * ar, n) / w, np.bincount(comp, gv * ar, n) / w
    vc = np.zeros(len(pos), np.int64)
    vc[idx.reshape(-1)] = np.repeat(comp, 3)
    lo, hi = np.full(n, np.inf), np.full(n, -np.inf)
    np.minimum.at(lo, vc, uv[:, 0])
    np.maximum.at(hi, vc, uv[:, 0])
    span = np.maximum(hi - lo, 1e-6)
    circ = np.clip(span / np.maximum(gu, 1e-6), 0.01, 10)  # mean girth of the piece
    wraps = np.maximum(1, np.round(circ / tile))
    t = np.clip(circ / wraps, tile * 0.35, tile * 1.5)     # thin twigs would otherwise show microscopic bark
    ku, kv = wraps / span, 1 / (np.maximum(gv, 1e-6) * t)
    return np.stack([(uv[:, 0] - lo[vc]) * ku[vc], uv[:, 1] * kv[vc]], 1).astype(np.float32)


def crown_shade(p, wood_pos, a):
    """(outward direction, 0-1 depth toward the crown surface) for points p, from the crown's own extent."""
    lp = a["leaf_pos"]
    top, base = lp[:, 1].max(), np.quantile(lp[:, 1], 0.02)
    c = np.array([np.median(lp[:, 0]), base + 0.42 * (top - base), np.median(lp[:, 2])])
    r = np.array([np.quantile(np.hypot(lp[:, 0] - c[0], lp[:, 2] - c[2]), 0.97)] * 2)
    ry = np.where(p[:, 1] > c[1], top - c[1], (c[1] - base) * 1.3 + 0.2)
    q = np.stack([(p[:, 0] - c[0]) / r[0], (p[:, 1] - c[1]) / ry, (p[:, 2] - c[2]) / r[1]], 1)
    return unit(q / np.stack([r[0] * np.ones(len(p)), ry, r[1] * np.ones(len(p))], 1)), np.clip(np.linalg.norm(q, axis=1), 0, 1)


def wood_part(a, meta, sp, mode, limit=None):
    pos, idx = a["wood_pos"], a["wood_idx"].astype(np.int64)
    v = pos[idx]
    ok = np.linalg.norm(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), axis=1) > 1e-10
    idx = idx[ok]
    comp = components(pos, idx)
    nrm, uv, rad = a.get("wood_nrm"), a.get("wood_uv"), a.get("wood_rad")
    idx = orient_outward(pos, idx, nrm, comp)
    if nrm is None:
        nrm = smooth_normals(pos, idx)
    plain = meta["mats"]["bark"].startswith("plain")
    if uv is None or np.ptp(uv) == 0:
        if mode == "native" and plain:
            uv = np.zeros((len(pos), 2), np.float32)
        else:
            src, uv, idx = cylinder_uv(pos, idx, comp)
            pos, nrm, rad = pos[src], nrm[src], rad[src] if rad is not None else None
    if mode == "shared":
        if meta["tool"] in ("treegen", "helios"):  # these run U along the branch and V around it
            uv = uv[:, ::-1]
        uv = shared_bark_uv(pos, uv, idx, comp, SHARED[sp]["tile"])
    _, dep = crown_shade(pos, None, a)
    base = np.quantile(a["leaf_pos"][:, 1], 0.02)
    inside = np.clip((pos[:, 1] - base) / (0.15 * (a["leaf_pos"][:, 1].max() - base)), 0, 1)
    shade = 1 - inside * 0.42 * (1 - dep) ** 0.8
    tex = f"shared/bark_{sp}" if mode == "shared" else None if plain else meta["mats"]["bark"]
    return dict(pos=pos, nrm=nrm, uv=uv, idx=idx.astype(np.uint32), shade=shade, comp=comp, rad=rad, tex=tex, tint="#ffffff" if mode == "shared" else meta["mats"]["barkTint"])


_FOLD = np.array([[-0.5, 0.0, 0.05], [0.0, 0.0, 0.0], [0.5, 0.0, 0.05], [-0.5, 1.0, -0.06], [0.0, 1.0, -0.12], [0.5, 1.0, -0.06]], np.float32)
_FOLD_T = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4]])


BLADES, BLADE_L, BLADE_W = 5, 0.7, 0.19  # tuft: number of needle bundles, their length and width relative to the spray


def needle_tufts(o, d, n, x, s, rng):
    m, k = len(o), BLADES
    pos, uv = np.empty((m, k, 4, 3)), np.empty((m, k, 4, 2))
    for i in range(k):
        az = 2 * np.pi * (i + rng.uniform(-0.25, 0.25, (m, 1))) / (k - 1)
        sp = np.radians(rng.uniform(5, 15, (m, 1)) if i == 0 else rng.uniform(32, 62, (m, 1)))
        side = np.cos(az) * x + np.sin(az) * n
        ax = unit(np.cos(sp) * d + np.sin(sp) * side)
        w = unit(np.cross(ax, unit(rng.normal(0, 1, (m, 3)))))
        b = o + d * (s[:, None] * 0.12 * i / k)
        L, W = (s * BLADE_L * (1.15 if i == 0 else 1))[:, None], (s * BLADE_W / 2)[:, None]
        c = rng.integers(0, 4, m)
        for j, (a, t) in enumerate(((-1, 0), (1, 0), (1, 1), (-1, 1))):
            pos[:, i, j] = b + ax * L * t + w * W * a
            uv[:, i, j] = np.stack([(c + 0.5 + 0.49 * a) / 4, np.full(m, 1.0 - t)], 1)
    q = (np.arange(m * k)[:, None, None] * 4 + np.array([[0, 1, 2], [0, 2, 3]])).reshape(-1, 3)
    return pos.reshape(-1, 3).astype(np.float32), uv.reshape(-1, 2).astype(np.float32), q, k * 4, k * 2


def shared_leaves(a, sp, stage, seed, density=1.0):
    """Replace the tool's leaves by the shared spray cards, on the tool's own leaf frames.

    Total leaf area is set from the species' leaf area index, so every tool carries the same amount of foliage;
    where the tool put it is what differs.
    """
    h = HABITS[sp]
    rng = np.random.default_rng([seed, 11])
    o, d, n, s0 = a["card_o"], a["card_d"], a["card_n"], a["card_s"][:, 0]
    s = h["spray"] * SIZE[stage]
    lp = a["leaf_pos"]
    ang = np.radians(np.arange(0, 180, 30))
    r = np.mean([np.ptp(np.quantile(lp[:, 0] * np.cos(t) + lp[:, 2] * np.sin(t), [0.01, 0.99])) for t in ang]) / 2
    target = h["lai"] * np.pi * r * r * {"juvenile": 0.75, "mid": 0.95, "mature": 1.0}[stage] * density
    per = SHARED[sp]["leaf_cover"] * s * s * (1.25 if sp != "PIST" else BLADES * BLADE_L * BLADE_W)  # 1.25: overlap hidden in the drawing
    want = max(40, int(target / per))
    if want < len(o):
        keep = np.sort(rng.choice(len(o), want, replace=False))
        o, d, n = o[keep], d[keep], n[keep]
        reuse = 1
    else:
        reuse = min(4, int(np.ceil(want / len(o))))  # too few sites: put several sprays on each, then enlarge a little
        o, d, n = np.repeat(o, reuse, 0), np.repeat(d, reuse, 0), np.repeat(n, reuse, 0)
        s = s * min(1.5, np.sqrt(want / len(o)))
        if reuse > 1:
            j = rng.normal(0, 0.55, d.shape) * (np.arange(len(d)) % reuse > 0)[:, None]
            d = unit(d + j)
            o = o - d * (s * 0.35 * rng.random((len(d), 1))) * (np.arange(len(d)) % reuse > 0)[:, None]
    m = len(o)
    n = unit(n + rng.normal(0, 0.25, (m, 3)) + [0, 0.35, 0])  # blades tend to face the sky
    n = unit(n - (n * d).sum(1, keepdims=True) * d)
    x = np.cross(d, n)
    if sp == "PIST":
        return (*needle_tufts(o, d, n, x, s * rng.uniform(0.8, 1.2, m), rng), o)
    size = (s * rng.uniform(0.8, 1.2, m))[:, None, None]
    f = _FOLD[None]
    flip = rng.choice([-1.0, 1.0], m)[:, None, None]
    pos = o[:, None] + size * (f[..., :1] * flip * x[:, None] + f[..., 1:2] * d[:, None] + f[..., 2:] * n[:, None]) - size * 0.08 * d[:, None]
    cell = rng.integers(0, 4, m)
    uv = np.stack([(f[..., 0] + 0.5) * 0.5 + (cell % 2)[:, None] * 0.5, (1 - f[..., 1]) * 0.5 + (cell // 2)[:, None] * 0.5], -1)
    tri = np.repeat(_FOLD_T[None], m, 0)
    tri[flip[:, 0, 0] < 0] = tri[flip[:, 0, 0] < 0][:, :, [0, 2, 1]]
    idx = tri + (np.arange(m) * 6)[:, None, None]
    return pos.reshape(-1, 3).astype(np.float32), uv.reshape(-1, 2).astype(np.float32), idx.reshape(-1, 3), 6, 4, o


def leaf_part(a, meta, sp, stage, mode, seed, density=1.0):
    if mode == "shared":
        pos, uv, idx, vpl, tpl, org = shared_leaves(a, sp, stage, seed, density)
        nrm = None
    else:
        pos, uv, idx, vpl, tpl = a["leaf_pos"], a["leaf_uv"].copy(), a["leaf_idx"].astype(np.int64), int(round(meta["vpl"])), int(round(meta["ipl"])) // 3
        uv[:, 1] = 1 - uv[:, 1]  # every generator here uses v-up; glTF is v-down
        nrm, org = a.get("leaf_nrm"), a["card_o"]
    n = len(pos) // vpl
    fn = np.cross(pos[idx[:, 1]] - pos[idx[:, 0]], pos[idx[:, 2]] - pos[idx[:, 0]])
    if nrm is None:
        ids = np.arange(len(pos))
        nrm = smooth_normals(pos, idx, ids)
    cen = np.repeat(pos.reshape(n, vpl, 3).mean(1), vpl, 0)
    out, dep = crown_shade(cen, None, a)
    # one normal set for both faces: leaf normal turned to the outer side, mixed with the crown's own surface normal
    nn = nrm * np.sign((nrm * out).sum(1, keepdims=True) + 1e-9)
    nn = unit(0.45 * nn + 0.75 * out + [0, 0.12, 0]).astype(np.float32)
    rng = np.random.default_rng([seed, 5])
    shade = (0.58 + 0.42 * dep**1.5) * np.repeat(rng.uniform(0.88, 1.10, n), vpl)
    tex = f"shared/leaf_{sp}" if mode == "shared" else None if meta["mats"]["leaf"] == "plain/solid" else meta["mats"]["leaf"]
    return dict(pos=pos, nrm=nn, uv=uv, idx=idx.astype(np.uint32), shade=np.clip(shade, 0, 1), vpl=vpl, tpl=tpl, tex=tex, tint="#ffffff" if mode == "shared" else meta["mats"]["leafTint"], cutoff=0.45 if mode == "shared" and sp == "PIST" else 0.4)


def compose(a, meta, sp, stage, mode, seed=1, density=1.0):
    return dict(wood=wood_part(a, meta, sp, mode), leaf=leaf_part(a, meta, sp, stage, mode, seed, density))
