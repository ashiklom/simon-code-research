"""Modular Tree (its C++ core, without the Blender add-on) and Helios' Weber-Penn plug-in."""
import math
import sys
import tempfile

import numpy as np

from .base import ROOT, SIZE, count, quad_cards, serve, timer, unit, z_up

sys.path.insert(0, str(ROOT / "tools"))


# ---------------------------------------------------------------- Modular Tree
MTREE = {  # crown shape, leaf preset
    "ACPL": ("Spherical", "Maple"), "QUPA": ("Conical", "Oak"), "GLTR": ("TendFlame", "Willow"),
    "ACRU": ("TendFlame", "Maple"), "QURU": ("Hemispherical", "Oak"), "PIST": ("Conical", "Pine"),
}


def mtree_params(q):
    sp, st, a, h, mods = q["species"], q["stage"], q["ask"], q["habit"], q["mods"]
    pine, honey, ex = sp == "PIST", sp == "GLTR", h["excurrent"] == 1
    H, R, dens = a["H"], a["cd"] / 2, mods.get("density", 1)
    a0, a1 = h["angle"]
    trunk_len = H * ({"juvenile": 0.93, "mid": 0.96, "mature": 0.98}[st] if ex else 0.72 if honey else 0.85)
    start = float(np.clip(a["cb"] / trunk_len, 0.02, 0.85))
    end = 0.97 if not ex else {"juvenile": 0.995, "mid": 0.985, "mature": 0.98}[st]
    span = trunk_len * (end - start)
    n2 = {"juvenile": 3.6, "mid": 2.6, "mature": 1.7}[st] * dens
    reach = R / math.sin(math.radians(min(80, a0 * 0.7 + a1 * 0.3)))
    r1 = max(0.02, a["dbh"] / 2 * 0.3)
    return dict(
        trunk=dict(length=trunk_len, start_radius=a["dbh"] / 2 * 1.12, end_radius=0.012 if ex else a["dbh"] * 0.12, shape=0.75 if ex else 0.6, up_attraction=0.8, resolution=2.0, randomness=0.12 if ex else 0.5),
        branches=dict(start=start, end=end, density=count(q) * (0.8 if ex else 0.75) / span, phillotaxis=137.5 if not pine else 72.0, length=reach * (1.05 if ex else 0.95),
                      start_angle=(a0 + a1) / 2, angle_variation=(a0 - a1) / 2 * (0.9 if ex else 0.7), start_radius=0.42 if not ex else 0.28, end_radius=0.15, randomness=0.35 if ex else (0.9 if honey else 0.6), flatness=0.2,
                      resolution=1.6, up_attraction=0.0 if sp == "QUPA" else 0.12, gravity=(4.0 if sp == "QUPA" else 2.0), stiffness=0.25, split_probability=0.05 if ex else 0.3, split_radius=0.75, split_angle=32.0, break_chance=0.0),
        twigs=dict(start=0.12, end=1.0, density=n2, phillotaxis=137.5 if not h["opposite"] else 180.0, length=max(0.35, reach * (0.32 if ex else 0.42)), start_angle=48.0, start_radius=0.5, end_radius=0.15,
                   randomness=0.6, flatness=0.35, resolution=1.8, up_attraction=0.15 if sp != "QUPA" else 0.0, gravity=2.0, stiffness=0.2, split_probability=0.35 if not ex else 0.15, split_radius=0.8, split_angle=35.0, break_chance=0.0),
        crown_shape=MTREE[sp][0], radial_n_points=6, smooth_iterations=2, main_branch_radius=r1,
        leaf=dict(preset=MTREE[sp][1], per_m2=None, size=(0.42 if not pine else 0.36) * (0.6 + 0.4 * SIZE[st])),
    )


def mtree(q):
    from m_tree import m_tree as mt

    p, rng = mtree_params(q), np.random.default_rng(q["seed"])
    const = lambda x: mt.PropertyWrapper(mt.ConstantProperty(float(x)))

    def branch(d, seed):
        b = mt.BranchFunction()
        b.seed = seed
        for k in ("length", "start_angle", "start_radius", "randomness"):
            setattr(b, k, const(d[k]))
        b.end_radius, b.flatness, b.resolution, b.break_chance = d["end_radius"], d["flatness"], d["resolution"], d["break_chance"]
        b.distribution.start, b.distribution.end, b.distribution.density, b.distribution.phillotaxis = d["start"], d["end"], d["density"], d["phillotaxis"]
        b.gravity.strength, b.gravity.stiffness, b.gravity.up_attraction = d["gravity"], d["stiffness"], d["up_attraction"]
        b.split.probability, b.split.radius, b.split.angle = d["split_probability"], d["split_radius"], d["split_angle"]
        return b

    with timer() as t:
        tr = mt.TrunkFunction()
        tr.seed = q["seed"]
        for k, v in p["trunk"].items():
            setattr(tr, k, v)
        b1, b2 = branch(p["branches"], q["seed"] + 1), branch(p["twigs"], q["seed"] + 2)
        b1.crown.shape = getattr(mt.CrownShape, p["crown_shape"])
        b1.crown.angle_variation = p["branches"]["angle_variation"]
        b1.add_child(b2)
        tr.add_child(b1)
        tree = mt.Tree()
        tree.set_trunk_function(tr)
        tree.execute_functions()
        mesher = mt.ManifoldMesher()
        mesher.radial_n_points, mesher.smooth_iterations = p["radial_n_points"], p["smooth_iterations"]
        m = mesher.mesh_tree(tree)
        g = leaf_shape(mt, p["leaf"]["preset"])
    v = np.asarray(m.get_vertices(), np.float32).reshape(-1, 3)
    # the add-on reverses the corner order (vertices and UVs) to flip the normals outward
    quads = np.asarray(m.get_polygons())[::-1].reshape(-1, 4)
    uvs = np.asarray(m.get_uvs(), np.float32).reshape(-1, 2)
    uvl = np.asarray(m.get_uv_loops())[::-1].reshape(-1, 4)
    rad, dirs = np.asarray(m.get_float_attribute("radius")), np.asarray(m.get_vector3_attribute("direction")).reshape(-1, 3)
    # split vertices at UV seams
    key = np.column_stack([quads.ravel(), uvl.ravel()])
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1, 4)
    pos, uv, vr = v[key[first, 0]], uvs[key[first, 1]], rad[key[first, 0]]
    tri = np.concatenate([inv[:, [0, 1, 2]], inv[:, [0, 2, 3]]]).astype(np.uint32)

    # Leaves: like the add-on's node group, scatter points over the thin branches' surface, area-weighted
    c, fr = v[quads], rad[quads].mean(1)
    fd, nrm = unit(dirs[quads].mean(1)), unit(np.cross(c[:, 2] - c[:, 0], c[:, 3] - c[:, 1]))
    depth = np.asarray(m.get_float_attribute("hierarchy_depth"))[quads].mean(1)
    thin = depth >= 1.5
    if thin.sum() < 50:
        thin = fr < np.quantile(fr, 0.6)
    else:  # and the tips of thicker branches and of the leader, once as thin as a twig
        thin |= fr < np.quantile(fr[thin], 0.7)
    ln = np.linalg.norm(c[:, 1] - c[:, 0], axis=1) + np.linalg.norm(c[:, 2] - c[:, 1], axis=1)
    w = np.where(thin, ln, 0)
    R, pine = q["ask"]["cd"] / 2, q["species"] == "PIST"
    size = p["leaf"]["size"]
    n = int(np.clip(q["habit"]["lai"] * math.pi * R * R / ((0.45 if q["species"] != "GLTR" else 0.2) * size * size), 300, 9000) * q["mods"].get("leaves", 1) * q["mods"].get("density", 1))
    p["leaf"].pop("per_m2")
    p["leaf"]["count"] = n
    pick = rng.choice(len(w), n, p=w / w.sum())
    o = c[pick, 0] + (c[pick, 2] - c[pick, 0]) * rng.random((n, 1))
    ang = np.radians(35 if pine else 50)
    d = unit(fd[pick] * np.cos(ang) + nrm[pick] * np.sin(ang) + rng.normal(0, 0.15, (n, 3)))
    side = unit(np.cross(d, [0, 0, 1]) + 1e-6)
    nn = unit(np.cross(side, d) + rng.normal(0, 0.35, (n, 3)))
    nn = unit(nn - (nn * d).sum(1, keepdims=True) * d)
    s = size * rng.uniform(0.75, 1.25, (n, 1))
    lv, luv, lt = g
    x = np.cross(d, nn)
    lp = (o[:, None] + s[:, None] * (lv[None, :, 0:1] * x[:, None] + lv[None, :, 1:2] * d[:, None] + lv[None, :, 2:3] * nn[:, None])).reshape(-1, 3)
    li = (lt[None] + (np.arange(n) * len(lv))[:, None, None]).reshape(-1, 3)
    return dict(wood_pos=z_up(pos), wood_uv=uv, wood_idx=tri, wood_rad=vr[:, None].astype(np.float32), leaf_pos=z_up(lp), leaf_uv=np.tile(luv, (n, 1)).astype(np.float32), leaf_idx=li.astype(np.uint32),
                card_o=z_up(o), card_d=z_up(d), card_n=z_up(nn), card_s=s.astype(np.float32)), dict(
        ms=t.ms, params=p, vpl=len(lv), ipl=lt.size, mats=dict(bark="plain/bark", leaf="plain/solid", barkTint=q["habit"]["bark"], leafTint=q["habit"]["leaf"]))


_leaf = {}


def leaf_shape(mt, name):
    """A leaf outline from Modular Tree's own leaf generator, base at the origin and unit length."""
    if name not in _leaf:
        pr = mt.get_leaf_preset(name)
        g = mt.LeafShapeGenerator()
        for k in dir(pr):
            if not k.startswith("_") and hasattr(g, k):
                setattr(g, k, getattr(pr, k))
        g.contour_resolution = 10
        g.enable_venation = False
        m = g.generate()
        v = np.asarray(m.get_vertices(), np.float32).reshape(-1, 3)
        f = np.asarray(m.get_polygons()).reshape(-1, 4)
        t = np.concatenate([f[:, [0, 1, 2]], f[:, [0, 2, 3]]])
        a = np.linalg.norm(np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]), axis=1)
        t = t[a > 1e-9]
        used, inv = np.unique(t, return_inverse=True)
        v, t = v[used], inv.reshape(-1, 3)
        ax = int(np.argmax(np.ptp(v, axis=0)))
        if ax == 0:
            v = v[:, [1, 0, 2]]
        v = v - [v[:, 0].mean(), v[:, 1].min(), 0]
        v = v / np.ptp(v[:, 1])
        if name == "Pine":  # the preset is one needle: a leaf site carries a tuft of them, simplified to a blade each
            w, k, rng = max(0.022, np.ptp(v[:, 0])), 14, np.random.default_rng(3)
            needle, vs, ts = np.array([[-w / 2, 0.0, 0], [w / 2, 0.0, 0], [0, 1.0, 0]]), [], []
            for i in range(k):
                a, b, f = rng.uniform(-0.75, 0.75), rng.uniform(-0.6, 0.6), i / k * 0.45
                x, y = np.array([np.cos(a), -np.sin(a), 0]), np.array([np.sin(a) * np.cos(b), np.cos(a) * np.cos(b), np.sin(b)])
                vs.append(needle[:, :1] * x + needle[:, 1:2] * y * 0.55 + [0, f, 0])
                ts.append(np.array([[0, 1, 2]]) + 3 * i)
            v, t = np.concatenate(vs), np.concatenate(ts)
        _leaf[name] = (v.astype(np.float32), v[:, :2] * [1, 1] + [0.5, 0], t)
    return _leaf[name]


# ---------------------------------------------------------------- Helios
HELIOS = {"ACPL": ("AspenLeaf", 1.0, 7), "QUPA": ("OakLeaf", 0.8, 0), "GLTR": ("PistachioLeaf", 0.8, 5), "ACRU": ("AspenLeaf", 1.0, 7), "QURU": ("OakLeaf", 0.85, 2), "PIST": ("OliveLeaf", 0.14, 0)}


def helios_params(q):
    sp, st, a, h, mods = q["species"], q["stage"], q["ask"], q["habit"], q["mods"]
    pine, honey, ex = sp == "PIST", sp == "GLTR", h["excurrent"] == 1
    H, R, dens = a["H"], a["cd"] / 2, mods.get("density", 1)
    a0, a1 = h["angle"]
    leaf, lx, shape = HELIOS[sp]
    n2 = max(4, round({"juvenile": 12, "mid": 19, "mature": 28}[st] * dens * (0.8 if ex else 1)))
    f = lambda *v: " ".join(f"{x:.5g}" for x in v)
    return dict(
        Shape=shape, BaseSize=f(np.clip(a["cb"] / H, 0.02, 0.8)), BaseSplits=0, BaseSplitSize=0.2, Scale=f(H), ScaleV=0, ZScale=1, ZScaleV=0,
        Ratio=f((a["dbh"] / 2 / H) / max(0.6, 1 - 1.37 / H)), RatioPower=1.25, Lobes=5, LobeDepth=0.05, Flare=0.5, Levels=3,
        nSegSplits="0 0 0 0", nSplitAngle="0 0 0 0", nSplitAngleV="0 0 0 0", nCurveRes="10 6 4 2",
        nCurve=f(0, -h["sweep"], 0, 0), nCurveV=f(6 if not honey else 25, 25 if not honey else 80, 35, 0), nCurveBack="0 0 0 0",
        nLength=f(1, np.clip(R / H / math.sin(math.radians(min(85, a0 * 0.8 + a1 * 0.2))), 0.03, 1.5), 0.28 if pine else 0.38, 0), nLengthV="0 0.03 0.06 0", nTaper="1 1 1 1",
        nDownAngle=f(0, (a0 + a1) / 2, 50, 48), nDownAngleV=f(0, -(a0 - a1) / 2, 10, 10), nRotate=f(0, 72 if pine else 137.5, 137.5, 137.5), nRotateV="0 14 14 10",
        nBranches=f(0, count(q), n2, 0), Leaves=max(3, round((16 if not pine else 26) * mods.get("leaves", 1))),
        LeafFile=f"plugins/weberpenntree/leaves/{leaf}.png", LeafScale=f((0.40 if not pine else 0.5) * (0.6 + 0.4 * SIZE[st])), LeafScaleX=lx, WoodFile="plugins/weberpenntree/wood/wood2.jpg",
    )


def helios(q):
    from pyhelios import Context, WeberPennTree

    p = helios_params(q)
    xml = '<?xml version="1.0"?>\n<helios>\n<WeberPennTree label="ptm">\n' + "".join(f"<{k}>{v}</{k}>\n" for k, v in p.items()) + "</WeberPennTree>\n</helios>\n"
    with tempfile.NamedTemporaryFile("w", suffix=".xml") as f, Context() as ctx, WeberPennTree(ctx) as w:
        f.write(xml)
        f.flush()
        with timer() as t:
            w.loadXML(f.name, silent=True)
            w.seedRandomGenerator(q["seed"])
            w.setTrunkSegmentResolution(10)
            w.setBranchSegmentResolution(5)
            w.setLeafSubdivisions(1, 1)
            tid = w.buildTree("ptm")
        wood = w.getTrunkUUIDs(tid) + w.getBranchUUIDs(tid)
        leaf = w.getLeafUUIDs(tid)
        vv = lambda ids: [np.array([[c.x, c.y, c.z] for c in ctx.getPrimitiveVertices(i)], np.float32) for i in ids]
        uu = lambda ids: [np.array([[c.x, c.y] for c in ctx.getPrimitiveTextureUV(i)], np.float32) for i in ids]
        wv, wu, lv, lu = vv(wood), uu(wood), vv(leaf), uu(leaf)
    wp, wuv = z_up(np.concatenate(wv)), np.concatenate(wu)
    # Helios returns loose triangles: weld them so normals can be smoothed
    key = np.round(np.column_stack([wp * 5000, wuv * 5000])).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    lp, luv = z_up(np.concatenate(lv)), np.concatenate(lu)
    n = len(lv)
    li = (np.arange(n)[:, None] * 4 + np.array([0, 1, 2, 0, 2, 3])).reshape(-1, 3)
    # leaf quads run along x: base edge = the one whose midpoint is nearer the twig (u = 0)
    base = np.argsort(luv.reshape(n, 4, 2)[0, :, 0])
    return dict(wood_pos=wp[first], wood_uv=wuv[first], wood_idx=inv.reshape(-1, 3).astype(np.uint32), leaf_pos=lp, leaf_uv=luv, leaf_idx=li.astype(np.uint32), **quad_cards(lp, 4, base[:2], base[2:])), dict(
        ms=t.ms, params=p, vpl=4, ipl=6, mats=dict(bark="helios/wood2", leaf="helios/" + HELIOS[q["species"]][0], barkTint="#ffffff", leafTint="#ffffff"),
        debug=dict(quad0=lp[:4].tolist(), uv0=luv[:4].tolist()))


if __name__ == "__main__":
    serve(dict(mtree=mtree, helios=helios))
