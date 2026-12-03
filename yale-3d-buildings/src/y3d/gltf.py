"""Minimal binary glTF / 3D Tiles writers (no dependencies beyond numpy)."""
import json
import struct

import numpy as np
from pyproj import Transformer

from . import mesh
from .config import CRS_M, ORIGIN_LAT, ORIGIN_LON


def _pad(b, n=4, fill=b"\x00"):
    return b + fill * ((n - len(b) % n) % n)


class Buf:
    def __init__(self):
        self.bin = b""
        self.views = []

    def add(self, data, target=None):
        self.bin = _pad(self.bin, 8)
        v = {"buffer": 0, "byteOffset": len(self.bin), "byteLength": len(data)}
        if target:
            v["target"] = target
        self.bin += data
        self.views.append(v)
        return len(self.views) - 1


def _to_yup(a):
    """local ENU (x east, y north, z up) -> glTF (x right, y up, z toward viewer)."""
    return np.column_stack([a[:, 0], a[:, 2], -a[:, 1]]).astype(np.float32)


def build_glb(V, N, ids, table=None, id_attr="_FEATURE_ID_0", center=None, F=None):
    """V, N: (n,3) local ENU; ids: per-vertex feature index within this tile (0..k-1).
    table: dict of column -> list (len k) written as an EXT_structural_metadata property table
    (ignored for legacy b3dm, where the batch table lives outside the glTF)."""
    center = np.zeros(3) if center is None else np.asarray(center, float)
    pos = _to_yup(V - center)
    nor = _to_yup(N)
    buf = Buf()
    acc = []
    k = int(ids.max()) + 1 if len(ids) else 0
    idt, idc = (np.uint16, 5123) if k < 65535 else (np.float32, 5126)
    v_pos = buf.add(pos.tobytes(), 34962)
    v_nor = buf.add(nor.tobytes(), 34962)
    v_id = buf.add(ids.astype(idt).tobytes(), 34962)
    acc.append({"bufferView": v_pos, "componentType": 5126, "count": len(pos), "type": "VEC3",
                "min": pos.min(axis=0).tolist(), "max": pos.max(axis=0).tolist()})
    acc.append({"bufferView": v_nor, "componentType": 5126, "count": len(pos), "type": "VEC3"})
    acc.append({"bufferView": v_id, "componentType": idc, "count": len(pos), "type": "SCALAR"})
    prim = {"attributes": {"POSITION": 0, "NORMAL": 1, id_attr: 2}, "material": 0, "mode": 4}
    if F is not None:
        it, ic = (np.uint16, 5123) if len(pos) < 65535 else (np.uint32, 5125)
        v_ix = buf.add(np.asarray(F).astype(it).tobytes(), 34963)
        acc.append({"bufferView": v_ix, "componentType": ic, "count": int(np.asarray(F).size), "type": "SCALAR"})
        prim["indices"] = 3
    g = {
        "asset": {"version": "2.0", "generator": "yale-3d-buildings"},
        "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "translation": _to_yup(center[None])[0].astype(float).tolist()}],
        "meshes": [{"primitives": [prim]}],
        "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1], "metallicFactor": 0,
                                                "roughnessFactor": 0.9}}],
        "accessors": acc,
    }
    if table is not None:
        props, schema_props = {}, {}
        for name, vals in table.items():
            sample = next((v for v in vals if v is not None), "")
            if isinstance(sample, str):
                enc = [("" if v is None else str(v)).encode("utf8") for v in vals]
                offs = np.concatenate([[0], np.cumsum([len(e) for e in enc])]).astype(np.uint32)
                props[name] = {"values": buf.add(b"".join(enc)), "stringOffsets": buf.add(offs.tobytes())}
                schema_props[name] = {"type": "STRING"}
            elif isinstance(sample, (int, np.integer)) and not isinstance(sample, bool):
                props[name] = {"values": buf.add(np.asarray(vals, np.uint32).tobytes())}
                schema_props[name] = {"type": "SCALAR", "componentType": "UINT32"}
            else:
                a = np.asarray([np.nan if v is None else v for v in vals], np.float32)
                props[name] = {"values": buf.add(a.tobytes())}
                schema_props[name] = {"type": "SCALAR", "componentType": "FLOAT32"}
        prim["extensions"] = {"EXT_mesh_features": {"featureIds": [
            {"featureCount": k, "attribute": 0, "propertyTable": 0}]}}
        g["extensions"] = {"EXT_structural_metadata": {
            "schema": {"id": "yale3d", "classes": {"building": {"properties": schema_props}}},
            "propertyTables": [{"class": "building", "count": k, "properties": props}]}}
        g["extensionsUsed"] = ["EXT_mesh_features", "EXT_structural_metadata"]
    g["bufferViews"] = buf.views
    binb = _pad(buf.bin)
    g["buffers"] = [{"byteLength": len(binb)}]
    js = _pad(json.dumps(g, separators=(",", ":")).encode(), 4, b" ")
    total = 12 + 8 + len(js) + 8 + len(binb)
    return (struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(js), b"JSON") + js
            + struct.pack("<I4s", len(binb), b"BIN\x00") + binb)


def build_b3dm(V, N, ids, table, center=None, F=None):
    """3D Tiles 1.0 Batched 3D Model: glTF with _BATCHID + JSON batch table."""
    glb = build_glb(V, N, ids, None, id_attr="_BATCHID", center=center, F=F)
    k = int(ids.max()) + 1 if len(ids) else 0
    ft = _pad(json.dumps({"BATCH_LENGTH": k}).encode(), 8, b" ")
    bt = _pad(json.dumps(table, separators=(",", ":")).encode(), 8, b" ")
    glb = _pad(glb, 8)
    total = 28 + len(ft) + len(bt) + len(glb)
    return struct.pack("<4sIIIIII", b"b3dm", 1, total, len(ft), 0, len(bt), 0) + ft + bt + glb


def enu_to_ecef():
    """Column-major 4x4: local ENU at the campus origin (ellipsoid height 0) -> ECEF."""
    lam, phi = np.radians(ORIGIN_LON), np.radians(ORIGIN_LAT)
    x, y, z = Transformer.from_crs("EPSG:4979", "EPSG:4978", always_xy=True).transform(ORIGIN_LON, ORIGIN_LAT, 0)
    e = [-np.sin(lam), np.cos(lam), 0]
    n = [-np.sin(phi) * np.cos(lam), -np.sin(phi) * np.sin(lam), np.cos(phi)]
    u = [np.cos(phi) * np.cos(lam), np.cos(phi) * np.sin(lam), np.sin(phi)]
    return [*e, 0, *n, 0, *u, 0, x, y, z, 1]


def enu_to_utm():
    """Column-major 4x4: local ENU -> UTM 18N metres (for engines working in a projected CRS).
    Includes the ~1.4 degree grid convergence."""
    t = Transformer.from_crs(mesh.LOCAL, CRS_M, always_xy=True)
    (x0, x1, x2), (y0, y1, y2) = t.transform([0, 1000, 0], [0, 0, 1000])
    ex, ey = (x1 - x0) / 1000, (y1 - y0) / 1000
    nx, ny = (x2 - x0) / 1000, (y2 - y0) / 1000
    return [ex, ey, 0, 0, nx, ny, 0, 0, 0, 0, 1, 0, x0, y0, 0, 1]
