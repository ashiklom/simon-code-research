"""L-Py + PlantGL worker (runs in the pixi `lpy` environment)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path

import numpy as np
from openalea.lpy import Lsystem
from openalea.plantgl.all import Tesselator

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ptm.workers.base import SIZE, count, quad_cards, serve, timer, z_up  # noqa: E402

LPY = str(Path(__file__).with_name("tree.lpy"))


def params(q):
    sp, st, a, h, mods = q["species"], q["stage"], q["ask"], q["habit"], q["mods"]
    pine, honey, ex = sp == "PIST", sp == "GLTR", h["excurrent"] == 1
    H, R, dens, k = a["H"], a["cd"] / 2, mods.get("density", 1), SIZE[st]
    cb = float(np.clip(a["cb"], 0.15, 0.8 * H))
    n = count(q)
    scaff = 0 if ex or st == "juvenile" and not honey else {"GLTR": 4, "ACPL": 4, "ACRU": 3, "QURU": 3}.get(sp, 0)
    ztop = H * 0.985 if not scaff else cb + (H - cb) * {"GLTR": 0.3, "ACPL": 0.55, "ACRU": 0.62, "QURU": 0.6}[sp]
    whorl = h["whorl"] if h["whorl"] > 1 else 2 if h["opposite"] else 1
    nodes = max(3, round(n / whorl * (1 if not scaff else 0.75 if not honey else 0.7)))
    twig = {"juvenile": 0.45, "mid": 0.8, "mature": 1.3}[st] * (0.8 if ex else 1)
    return dict(
        seed=q["seed"], H=H, R=R, cb=cb, ztop=ztop, r0=a["dbh"] / 2 / (1 - 1.37 / (H if not scaff else H * 1.35)) ** 0.8, taper=0.8, scaffolds=scaff,
        step0=0.6, node=(ztop - cb) / nodes, whorl=whorl, phyllo=36.0 if pine else 90.0 if h["opposite"] else 137.5, a0=h["angle"][0], a1=h["angle"][1], profile=h["profile"],
        limb_r=0.0085 if ex else 0.0105, wander=0.6 if ex else 1.6 if not honey else 2.5, limb_wander=7.0 if ex else 10.0 if not honey else 15.0, sweep=h["sweep"] * 1.5, opposite=h["opposite"], bare=0.18 if not honey else 0.22,
        shoot={"juvenile": 0.16, "mid": 0.27, "mature": 0.42}[st] / dens * (1.5 if h["opposite"] else 1), twig=twig, twig_angle=48.0, leaf_width=0.12 if pine else 1.0, leaf_step=0.17 if not pine else 0.14, leaf_from=0.25, branchlets=st != "juvenile" and dens >= 0.8, leaf_angle=45.0 if not pine else 34.0, tuft=5 if pine else 1,
        leaf=(0.42 if not pine else 0.36) * (0.6 + 0.4 * k) / max(0.5, mods.get("leaves", 1)) ** 0.0,
    )


def nodes_of(p):
    return int(p["cb"] / p["step0"] + (p["ztop"] - p["cb"]) / p["node"]) + 2


def lpy(q):
    p = params(q)
    with timer() as t:
        ls = Lsystem(LPY, {"PAR": p})
        steps = nodes_of(p) + 24
        string = ls.derive(steps)
        while any(m.name in ("Trunk", "Limb", "Twig", "Leaves") for m in string):  # until nothing is left to grow
            string = ls.derive(string, steps, 12)
            steps += 12
        scene = ls.sceneInterpretation(string)
        pos, tri, leaves, base = [], [], [], 0
        for sh in scene:
            if sh.appearance.name == "Color_2" or sh.appearance.getName() == "Color_2":
                sh.apply(TES)
                leaves.append(np.array([tuple(v) for v in TES.result.pointList], np.float32))
            else:
                sh.apply(TES)
                r = TES.result
                v = np.array([tuple(x) for x in r.pointList], np.float32)
                pos.append(v)
                tri.append(np.array([tuple(x) for x in r.indexList], np.uint32) + base)
                base += len(v)
    lp = z_up(np.concatenate(leaves))
    n = len(leaves)
    vpl = len(lp) // n
    wp, wi = np.concatenate(pos), np.concatenate(tri)
    key = np.round(wp * 1e5).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    wi = inv.reshape(-1)[wi].astype(np.uint32)
    li = (np.arange(n)[:, None] * 4 + np.array([0, 1, 2, 0, 2, 3])).reshape(-1, 3)
    uv = np.tile(np.array([[0, 0], [1, 0], [1, 1], [0, 1]], np.float32), (n, 1))
    p.pop("profile")
    return dict(wood_pos=z_up(wp[first]), wood_idx=wi, leaf_pos=lp, leaf_uv=uv, leaf_idx=li.astype(np.uint32), **quad_cards(lp, 4)), dict(
        ms=t.ms, params=p, vpl=vpl, ipl=6, mats=dict(bark="plain/bark", leaf="plain/leaf" if q["species"] != "PIST" else "plain/leaf", barkTint=q["habit"]["bark"], leafTint=q["habit"]["leaf"]))


TES = Tesselator()

if __name__ == "__main__":
    serve(dict(lpy=lpy))
