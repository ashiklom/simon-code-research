"""Mesh helpers: local frame, polygon extrusion, simple roof shapes."""
import mapbox_earcut as earcut
import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import LineString, Polygon
from shapely.ops import split

from .config import CRS_M, ORIGIN_LAT, ORIGIN_LON

# Local east-north frame: transverse Mercator centred on the campus (k=1), so x/y are metres
# east/north of the origin to within millimetres over the ~3 km extent.
LOCAL = (f"+proj=tmerc +lat_0={ORIGIN_LAT} +lon_0={ORIGIN_LON} +k=1 +x_0=0 +y_0=0 "
         "+ellps=GRS80 +units=m +no_defs")
_T = Transformer.from_crs(CRS_M, LOCAL, always_xy=True)


def to_local(geom):
    return shapely.transform(geom, lambda a: np.column_stack(_T.transform(a[:, 0], a[:, 1])))


def _rings(poly):
    poly = shapely.geometry.polygon.orient(poly, 1.0)  # exterior CCW, holes CW
    rings = [np.asarray(poly.exterior.coords)[:-1]] + [np.asarray(r.coords)[:-1] for r in poly.interiors]
    return [r[:, :2] for r in rings if len(r) >= 3]


def cap(poly, zfun):
    """Triangulated top surface of a polygon; z from zfun(xy)->z. Returns (V, F)."""
    rings = _rings(poly)
    if not rings:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    xy = np.vstack(rings)
    ends = np.cumsum([len(r) for r in rings]).astype(np.uint32)
    tri = earcut.triangulate_float64(xy, ends).reshape(-1, 3)
    return np.column_stack([xy, zfun(xy)]), tri


def walls(poly, ztop, zbot=0.0):
    """Vertical quads along every ring, from zbot up to ztop(xy). Unshared vertices."""
    V, F = [], []
    n = 0
    for ring in _rings(poly):
        a, b = ring, np.roll(ring, -1, axis=0)
        za, zb = ztop(a), ztop(b)
        m = len(a)
        zb0 = np.full(m, zbot)
        quad = np.stack([np.column_stack([a, zb0]), np.column_stack([b, zb0]),
                         np.column_stack([b, zb]), np.column_stack([a, za])], axis=1)  # m,4,3
        V.append(quad.reshape(-1, 3))
        base = n + 4 * np.arange(m)[:, None]
        F.append(np.vstack([base + [0, 1, 2], base + [0, 2, 3]]))
        n += 4 * m
    if not V:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    return np.vstack(V), np.vstack(F)


def merge(parts):
    V, F, n = [], [], 0
    for v, f in parts:
        if len(f):
            V.append(v)
            F.append(f + n)
            n += len(v)
    if not V:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    return np.vstack(V), np.vstack(F)


def extrude(poly, h, zbot=0.0):
    """Flat-topped prism (LoD1)."""
    z = lambda xy: np.full(len(xy), float(h))  # noqa: E731
    return merge([cap(poly, z), walls(poly, z, zbot)])


def gable(poly, eave, ridge, hip=False):
    """Pitched roof over a polygon: ridge along the long axis of the minimum rotated rectangle,
    eaves on the long sides. hip=True also slopes the two short ends. Returns (V, F)."""
    rect = np.asarray(poly.minimum_rotated_rectangle.exterior.coords)[:4]
    e1, e2 = rect[1] - rect[0], rect[3] - rect[0]
    if np.hypot(*e1) < np.hypot(*e2):
        e1, e2 = e2, e1
    L, W = np.hypot(*e1), np.hypot(*e2)
    if W < 0.5 or L < 0.5:
        return extrude(poly, ridge)
    u, v = e1 / L, e2 / W
    c = rect[0] + e1 / 2 + e2 / 2

    def z(xy):
        d = np.abs((xy - c) @ v) / (W / 2)
        f = 1 - np.clip(d, 0, 1)
        if hip:
            end = (L / 2 - np.abs((xy - c) @ u)) / (W / 2)
            f = np.minimum(f, np.clip(end, 0, 1))
        return eave + (ridge - eave) * f

    cuts = [LineString([c - u * L, c + u * L])]
    if hip and L > W:
        k = L / 2 - W / 2
        for s in (-1, 1):
            p = c + s * u * k
            cuts += [LineString([p, p + s * u * W + v * W]), LineString([p, p + s * u * W - v * W])]
    pieces = [poly]
    for ln in cuts:
        nxt = []
        for p in pieces:
            try:
                nxt += [g for g in split(p, ln).geoms if g.geom_type == "Polygon" and g.area > 1e-4]
            except Exception:
                nxt.append(p)
        pieces = nxt
    parts = [cap(p, z) for p in pieces]
    # walls follow the roof edge: densify so the gable-end peak is represented
    dense = shapely.segmentize(poly, max(W / 2, 0.5))
    snap = [p for p in [c - u * (L / 2), c + u * (L / 2)]]
    parts.append(walls(dense, z))
    del snap
    return merge(parts)


def face_normals_unshared(V, F):
    """Explode to unshared vertices with flat normals (for crisp building shading)."""
    P = V[F]  # f,3,3
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    ok = ln[:, 0] > 1e-12
    P, n = P[ok], n[ok] / ln[ok]
    return P.reshape(-1, 3), np.repeat(n, 3, axis=0), np.arange(len(P) * 3).reshape(-1, 3)


def volume(V, F):
    """Signed volume of a mesh closed against the z=0 plane: integrates the top surface, so
    works for our open-bottomed shells (walls contribute zero)."""
    P = V[F]
    a = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])[:, 2] / 2  # signed projected area
    return float((a * P[:, :, 2].mean(axis=1)).sum())
