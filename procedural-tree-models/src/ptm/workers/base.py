"""JSON-lines request loop shared by the Python generators, and small mesh helpers."""
import contextlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

import numpy as np

from .. import tmsh

ROOT = Path(__file__).resolve().parents[3]
HABITS = json.loads((ROOT / "src/ptm/habits.json").read_text())
SIZE = {"juvenile": 0.5, "mid": 0.8, "mature": 1.0}  # foliage cards shrink on small trees


def count(q):
    return max(3, round(q["habit"]["primaries"][q["stage"]] * q.get("mods", {}).get("density", 1)))


def z_up(a):
    """Blender/Helios (x, y, z-up) to y-up."""
    a = np.asarray(a, dtype=np.float32).reshape(-1, 3)
    return np.stack([a[:, 0], a[:, 2], -a[:, 1]], 1)


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def quad_cards(pos, vpl, base=(0, 1), tip=(2, 3)):
    """Leaf frames (base point, axis, normal, length) from leaves of `vpl` vertices each."""
    p = pos.reshape(-1, vpl, 3)
    o = p[:, list(base)].mean(1)
    d = p[:, list(tip)].mean(1) - o
    s = np.linalg.norm(d, axis=1)
    n = np.cross(p[:, base[1]] - p[:, base[0]], d)
    return dict(card_o=o, card_d=unit(d), card_n=unit(n), card_s=s[:, None])


def serve(tools):
    out = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)  # generators print freely; keep stdout for replies
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            q = json.loads(line)
            q["habit"] = HABITS[q["species"]]
            q.setdefault("mods", {})
            with contextlib.redirect_stdout(sys.stderr):
                arrays, meta = tools[q["tool"]](q)
            tmsh.write(q["out"], arrays, dict(meta, tool=q["tool"]))
            rep = dict(ok=True, ms=meta["ms"])
        except Exception:
            rep = dict(ok=False, error=traceback.format_exc())
        out.write(json.dumps(rep) + "\n")
        out.flush()


class timer:
    def __enter__(self):
        self.t = time.perf_counter()
        return self

    def __exit__(self, *a):
        self.ms = (time.perf_counter() - self.t) * 1000
