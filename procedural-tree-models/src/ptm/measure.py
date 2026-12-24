"""Measure a tree mesh the way a survey crew would, so every generator is judged by the same ruler."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import ConvexHull, QhullError

BH = 1.37  # breast height, m
_ANG = np.radians(np.arange(0, 180, 10))
_DIR = np.stack([np.cos(_ANG), np.sin(_ANG)])


def girth_diameter(pos, idx, y=BH):
    """Diameter of a tape pulled around the stem at height y (convex girth / pi), ignoring other stems or limbs."""
    h = pos[:, 1][idx]
    cut = idx[(h.min(1) < y) & (h.max(1) >= y)]
    if not len(cut):
        return 0.0
    pts, ea, eb = [], [], []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        p, q = pos[cut[:, a]], pos[cut[:, b]]
        m = (p[:, 1] < y) != (q[:, 1] < y)
        t = np.where(m, (y - p[:, 1]) / np.where(m, q[:, 1] - p[:, 1], 1), np.nan)
        pts.append((p + (q - p) * t[:, None])[:, [0, 2]])
    seg = np.stack(pts, 1)  # tri x 3 edges x 2, one of them nan
    seg = np.stack([s[~np.isnan(s[:, 0])][:2] for s in seg])
    key, inv = np.unique(np.round(seg.reshape(-1, 2), 4), axis=0, return_inverse=True)
    inv = inv.reshape(-1, 2)
    n, lab = connected_components(coo_matrix((np.ones(len(inv)), (inv[:, 0], inv[:, 1])), (len(key), len(key))), directed=False)
    best = 0.0
    for c in range(n):
        p = key[lab == c]
        if len(p) < 3:
            continue
        try:
            best = max(best, ConvexHull(p).area / np.pi)  # 2-D: .area is the perimeter
        except QhullError:
            pass
    return best


def crown(leaf_pos):
    """(crown diameter averaged over 18 directions, crown centre x/z)."""
    w = leaf_pos[:, [0, 2]] @ _DIR
    lo, hi = np.quantile(w, 0.0005, axis=0), np.quantile(w, 0.9995, axis=0)
    return float((hi - lo).mean())


def crown_base(card_o, card_d, card_s):
    """Height below which only 2% of the foliage area lies."""
    y = card_o[:, 1] + 0.5 * card_d[:, 1] * card_s[:, 0]
    w = card_s[:, 0] ** 2
    i = np.argsort(y)
    c = np.cumsum(w[i])
    return float(y[i][np.searchsorted(c, 0.02 * c[-1])])


def measure(a):
    top = max(float(np.quantile(a["leaf_pos"][:, 1], 0.9995)), float(a["wood_pos"][:, 1].max()))
    return dict(H=top, dbh=float(girth_diameter(a["wood_pos"], a["wood_idx"])), cd=crown(a["leaf_pos"]), cb=crown_base(a["card_o"], a["card_d"], a["card_s"]))
