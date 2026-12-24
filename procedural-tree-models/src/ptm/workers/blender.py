"""Sapling Tree Gen and friggog/tree-gen, driven headless through Blender's `bpy` module."""
import importlib
import math
import random
import sys
import types

import bpy
import numpy as np

from .base import ROOT, SIZE, count, quad_cards, serve, timer, unit, z_up

# Both are Blender add-ons: load them as packages without running the UI registration in __init__.py
for name, path in (("ptm_sapling", ROOT / "tools/sapling"), ("ptm_treegen", ROOT / "vendor/tree-gen")):
    pkg = types.ModuleType(name)
    pkg.__path__ = [str(path)]
    sys.modules[name] = pkg


def reset():
    for coll in (bpy.data.objects, bpy.data.meshes, bpy.data.curves, bpy.data.hair_curves):
        for d in list(coll):
            coll.remove(d)


def mesh_arrays(ob, deps):
    """Evaluated triangles of an object with split (per-corner) UVs, welded where identical."""
    ev = ob.evaluated_get(deps)
    me = ev.to_mesh()
    me.calc_loop_triangles()
    n = len(me.loops)
    lv = np.empty(n, np.int32)
    me.loops.foreach_get("vertex_index", lv)
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    tri = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("loops", tri)
    uv = np.zeros(n * 2, np.float32)
    if me.uv_layers:
        me.uv_layers[0].data.foreach_get("uv", uv)
    ev.to_mesh_clear()
    return co.reshape(-1, 3), lv, uv.reshape(-1, 2), tri.reshape(-1, 3)


def weld(co, lv, uv, tri):
    key = np.column_stack([lv, np.round(uv * 4096).astype(np.int64)])
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    return co[lv[first]], uv[first], inv.reshape(-1)[tri].astype(np.uint32)


# ---------------------------------------------------------------- Sapling
SAPLING = {  # preset, leaf texture, bark texture, crown shape
    "ACPL": ("acer", "norway_maple_cluster", "furrowed", "7"),
    "QUPA": ("black_oak", "black_oak_cluster", "oak", "0"),
    "GLTR": ("silver_birch", "black_tupelo_cluster", "furrowed", "5"),
    "ACRU": ("small_maple", "sugar_maple_cluster", "maple", "7"),
    "QURU": ("black_oak", "black_oak_cluster", "oak", "2"),
    "PIST": ("monterey_pine", "", "pine", "0"),
}
_sap = {}


def sapling_settings(q):
    from ptm_sapling.presets import PresetStore
    from ptm_sapling.settings import TreeSettings

    sp, st, a, h, mods = q["species"], q["stage"], q["ask"], q["habit"], q["mods"]
    preset, leaf, bark, _ = SAPLING[sp]
    if preset not in _sap:
        _sap[preset] = dict(TreeSettings(PresetStore._read(ROOT / f"tools/sapling/presets/{preset}.py")).migrate().values)
    s = dict(_sap[preset])
    pine, honey, ex = sp == "PIST", sp == "GLTR", h["excurrent"] == 1
    dens, R, H = mods.get("density", 1), a["cd"] / 2, a["H"]
    a0, a1 = h["angle"]
    n1 = count(q)
    n2 = {"juvenile": 10, "mid": 15, "mature": 21}[st]
    levels = 3
    # customShape: length factor at the crown base, at its widest point, the widest point's height, and at the top
    prof = np.array(h["profile"])
    peak = prof[prof[:, 1].argmax()]
    top = float(np.interp(0.92, prof[:, 0], prof[:, 1]))
    s.update(
        seed=q["seed"], levels=levels, scale=H, scaleV=0.0, scale0=1.0, scaleV0=0.0, trunks=1, baseSplits=0,
        ratio=(a["dbh"] / 2 / H) / max(0.6, 1 - 1.37 / H), ratioPower=1.25, rootFlare=1.25, minRadius=0.003, autoTaper=True, taper=(1.0, 1.0, 1.0, 1.0), taperCrown=0.0,
        baseSize=float(np.clip(a["cb"] / H, 0.02, 0.8)), baseSize_s=0.12,
        shape="8", customShape=(float(prof[0, 1]), 1.0, float(np.clip(peak[0], 0.05, 0.95)), max(0.08, top)),
        length=(1.0, float(np.clip(R / H / math.sin(math.radians(min(85, a0 * 0.8 + a1 * 0.2))), 0.03, 1.5)), 0.36 if not pine else 0.28, 0.2), lengthV=(0.0, 0.06, 0.08, 0.0),
        branches=(0, n1, max(3, round(n2 * dens)), 0), segSplits=(0.0 if ex else 0.15, 0.0 if pine else 0.25, 0.0, 0.0),
        splitAngle=(12.0, 22.0, 0.0, 0.0), splitAngleV=(4.0, 6.0, 0.0, 0.0), splitByLen=True, splitHeight=0.45,
        useOldDownAngle=False, downAngle=(90.0, float(a0), 50.0, 45.0), downAngleV=(0.0, float(a1 - a0), 10.0, 10.0),
        rotate=(99.5, 72.0 if pine else 137.5, 137.5, 137.5), rotateV=(8.0, 14.0, 10.0, 0.0), nrings=max(3, n1 // 5) if pine else 0,
        curve=(0.0, float(-h["sweep"]), 0.0, 0.0), curveBack=(0.0, 0.0, 0.0, 0.0), curveV=(8.0 if not honey else 30.0, 30.0 if not honey else 110.0, 40.0, 0.0),
        bendV=(0.0, 0.0, 0.0, 0.0), helix=(False,) * 4, attractUp=(0.0, 0.0, 0.25 if sp != "QUPA" else 0.0, 0.0), attractOut=(0.0, 0.0, 0.0, 0.0),
        curveRes=(10, 6, 3, 1), resU=1, bevelRes=1, branchDist=1.0, prune=False,
        leafDupliObj="", makeMesh=False, useRig=False, windAnim=False, leafFlutter=False, showLeaves=True, blossomRate=0.0,
        leafShape="rect", leafTexture=leaf or "black_oak_cluster", barkTexture=bark, leafDist="6", leafDownAngle=48.0, leafDownAngleV=10.0,
        leaves=max(3, round((11 if not pine else 34) * mods.get("leaves", 1))), leafScale=(0.62 if not pine else 0.45) * SIZE[st], leafScaleX=0.95 if not pine else 0.10, leafScaleT=0.0, leafScaleV=0.2, horzLeaves=not pine, leafMaterial=True,
    )
    return s


def sapling(q):
    from ptm_sapling.generator import TreeGenerator
    from ptm_sapling.settings import TreeSettings

    reset()
    s = sapling_settings(q)
    with timer() as t:
        res = TreeGenerator(types.SimpleNamespace(**s), bpy.context, [bpy.context.scene.collection]).generate(TreeSettings(s))
        deps = bpy.context.evaluated_depsgraph_get()
        co, uv, tri = weld(*mesh_arrays(res.root, deps))
    leaves = res.role("leaves")
    lco, lv, luv, ltri = mesh_arrays(leaves, deps)
    lp = z_up(lco[lv])
    # corners arrive as (0.5,0) (0.5,1) (-0.5,1) (-0.5,0)
    cards = quad_cards(lp, 4, (0, 3), (1, 2))
    pine = q["species"] == "PIST"
    keep = {k: v for k, v in s.items() if not k.startswith(("wind", "gust", "flutter", "joint", "blossom", "prune"))}
    return dict(wood_pos=z_up(co), wood_uv=uv, wood_idx=tri, leaf_pos=lp, leaf_uv=luv, leaf_idx=ltri.astype(np.uint32), **cards), dict(
        ms=t.ms, params=dict(base=SAPLING[q["species"]][0], settings=keep), vpl=4, ipl=6,
        mats=dict(bark="sapling/bark_" + s["barkTexture"], leaf="plain/leaf" if pine else "sapling/leaf_" + s["leafTexture"], barkTint="#ffffff", leafTint=q["habit"]["leaf"] if pine else "#ffffff"))


# ---------------------------------------------------------------- tree-gen
TREEGEN = {"ACPL": ("acer", 5, 7), "QUPA": ("black_oak", 6, 0), "GLTR": ("silver_birch", 2, 5), "ACRU": ("acer", 5, 7), "QURU": ("black_oak", 6, 2), "PIST": ("small_pine", 10, 0)}


def treegen_params(q):
    sp, st, a, h, mods = q["species"], q["stage"], q["ask"], q["habit"], q["mods"]
    preset, leaf_shape, shape = TREEGEN[sp]
    p = dict(importlib.import_module(f"ptm_treegen.parametric.tree_params.{preset}").params)
    pine, honey, ex = sp == "PIST", sp == "GLTR", h["excurrent"] == 1
    H, R, dens = a["H"], a["cd"] / 2, mods.get("density", 1)
    a0, a1 = h["angle"]
    n1, n2 = count(q), max(6, round({"juvenile": 14, "mid": 24, "mature": 34}[st] * dens * (0.6 if ex else 1)))
    k = SIZE[st]
    whorl = 3 if st == "juvenile" else 5
    # (whorls appear only if a stem segment receives at least branch_dist + 1 branches, hence curve_res for pine)
    p.update(
        shape=shape, g_scale=H, g_scale_v=0, levels=3, ratio=(a["dbh"] / 2 / H) / max(0.6, 1 - 1.37 / H), ratio_power=1.3, flare=0.5, base_splits=0,
        base_size=[float(np.clip(a["cb"] / H, 0.02, 0.8)), 0.12, 0.05, 0.05], branches=[1, n1, n2, 0],
        length=[1, float(np.clip(R / H / math.sin(math.radians(min(85, a0 * 0.8 + a1 * 0.2))), 0.03, 1.5)), 0.26 if pine else 0.36, 0.3], length_v=[0, 0.05, 0.06, 0],
        # a negative variation makes the angle change along the parent instead of randomly
        down_angle=[0, (a0 + a1) / 2, 50, 45], down_angle_v=[0, -(a0 - a1) / 2, 10, 10], rotate=[0, 72 if pine else 137.5, 137.5, 137.5], rotate_v=[0, 14, 14, 0],
        branch_dist=[0, whorl if pine else 0, 0, 0], taper=[1, 1, 1, 1], seg_splits=[0, 0 if ex else 0.1, 0, 0], split_angle=[10, 18, 0, 0], split_angle_v=[2, 5, 0, 0],
        curve_res=[8 if not pine else int(np.clip(n1 * 0.9 / (1 - a["cb"] / H) / (whorl + 1), 2, 8)), 5, 2, 1], curve=[0, -h["sweep"], 0, 0], curve_back=[0, 0, 0, 0], curve_v=[8 if not honey else 40, 30 if not honey else 100, 30, 0], bend_v=[0, 20, 0, 0],
        tropism=[0, 0, 0.3 if sp != "QUPA" else 0], leaf_shape=leaf_shape, leaf_blos_num=max(4, round((50 if pine else 34 if honey else 18) * mods.get("leaves", 1) * (0.7 if st == "juvenile" else 1))),
        leaf_scale=(0.34 if not pine else 0.3) * (1.25 if honey else 1) * (0.6 + 0.4 * k), leaf_scale_x=0.9 if not pine else 0.25, leaf_bend=0.2, blossom_rate=0, prune_ratio=0,
    )
    return p


def treegen(q):
    gen = importlib.import_module("ptm_treegen.parametric.gen")
    TreeParam = importlib.import_module("ptm_treegen.parametric.tree_params.tree_param").TreeParam
    p = treegen_params(q)
    reset()
    random.seed(q["seed"])
    with timer() as t:
        tree = gen.Tree(TreeParam(p), True)
        tree.make()
        stems = [o for o in bpy.data.objects if o.type == "CURVE"]
        for i, o in enumerate(sorted(stems, key=lambda o: o.name)):
            c = o.data
            c.resolution_u, c.bevel_resolution = 1, (2, 1, 0, 0)[min(3, i)]
        deps = bpy.context.evaluated_depsgraph_get()
        parts, base = [], 0
        for o in sorted(stems, key=lambda o: o.name):
            co, uv, tri = weld(*mesh_arrays(o, deps))
            if len(tri):
                parts.append((co, uv, tri + base))
                base += len(co)
    leaves = next(o for o in bpy.data.objects if o.name.startswith("Leaves"))
    lco, lv, luv, ltri = mesh_arrays(leaves, deps)
    n = len(tree.leaves_array)
    vpl, ipl = len(lco) // n, ltri.size // n
    pos = np.array([l.position for l in tree.leaves_array], np.float32)
    d, r = (np.array([getattr(l, k) for l in tree.leaves_array], np.float32) for k in ("direction", "right"))
    lp = z_up(lco)
    o, d, r = z_up(pos), unit(z_up(d)), unit(z_up(r))
    size = np.linalg.norm(lp.reshape(n, vpl, 3) - o[:, None], axis=2).max(1)
    return dict(wood_pos=z_up(np.concatenate([x[0] for x in parts])), wood_uv=np.concatenate([x[1] for x in parts]), wood_idx=np.concatenate([x[2] for x in parts]).astype(np.uint32),
                leaf_pos=lp, leaf_uv=np.zeros((len(lp), 2), np.float32), leaf_idx=lv[ltri].astype(np.uint32),
                card_o=o, card_d=d, card_n=unit(np.cross(r, d)), card_s=size[:, None]), dict(
        ms=t.ms, params=dict(base=TREEGEN[q["species"]][0], **p), vpl=vpl, ipl=ipl,
        mats=dict(bark="plain/bark", leaf="plain/solid", barkTint=q["habit"]["bark"], leafTint=q["habit"]["leaf"]))


if __name__ == "__main__":
    serve(dict(sapling=sapling, treegen=treegen))
