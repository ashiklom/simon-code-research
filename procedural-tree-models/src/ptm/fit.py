"""Fit each generator to the survey: ask, measure, adjust what is asked for, repeat; then scale away the rest.

``python -m ptm.fit [--tools a,b] [--species ..] [--stages ..] [--variants ..] [--jobs 4]`` writes
``data/fit/<id>.tmsh`` (the fitted mesh) and ``data/fit/<id>.json`` (targets, measurements, parameters).
"""
import argparse
import json
import os
import subprocess
import tempfile
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import tmsh
from .allometry import crown_m, height_m
from .compose import scale
from .measure import measure

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/fit"
TOOLS = ["eztree", "seedthree", "treejs", "sapling", "treegen", "mtree", "lpy", "helios"]
STAGES = ["juvenile", "mid", "mature"]
VARIANTS = {  # built for mature trees only, except the baseline
    "base": {}, "seed": {}, "sparse": {"density": 0.55}, "dense": {"density": 1.6}, "dbhonly": {},
}
PIXI = str(Path.home() / ".pixi/bin/pixi") if (Path.home() / ".pixi/bin/pixi").exists() else "pixi"


def command(tool):
    if tool in ("eztree", "seedthree", "treejs"):
        return ["node", "js/worker.mjs"]
    if tool == "lpy":
        return [str(ROOT / ".pixi/envs/lpy/bin/python"), "lpy/worker.py"]
    return [str(ROOT / ".pixi/envs/default/bin/python"), "-m", "ptm.workers." + ("blender" if tool in ("sapling", "treegen") else "scientific")]


class Worker:
    def __init__(self, tool):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        if tool == "lpy":
            env["CONDA_PREFIX"] = str(ROOT / ".pixi/envs/lpy")
        else:
            env["LD_LIBRARY_PATH"] = str(ROOT / ".pixi/envs/default/lib")
        self.p = subprocess.Popen(command(tool), cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.tmp = tempfile.NamedTemporaryFile(suffix=".tmsh")

    def __call__(self, **q):
        self.p.stdin.write(json.dumps(dict(q, out=self.tmp.name)) + "\n")
        self.p.stdin.flush()
        for line in self.p.stdout:
            if line.startswith("{"):
                r = json.loads(line)
                if not r["ok"]:
                    raise RuntimeError(r["error"])
                return tmsh.read(self.tmp.name)
        raise RuntimeError("worker died")


def target_of(spec, variant):
    t = dict(H=spec["height_m"], dbh=spec["dbh_cm"] / 100, cd=spec["crown_diameter_m"], cb=spec["crown_base_height_m"])
    if variant == "dbhonly":  # what the record would give with only species and DBH: equations, no setting, no scatter
        h = height_m(spec["species_code"], spec["dbh_cm"])
        t = dict(H=h, dbh=t["dbh"], cd=crown_m(spec["species_code"], spec["dbh_cm"]), cb=0.2 * h)
    return t


def errors(m, t):
    return dict(H=m["H"] / t["H"] - 1, dbh=m["dbh"] / t["dbh"] - 1, cd=m["cd"] / t["cd"] - 1, cb=(m["cb"] - t["cb"]) / t["H"])


def fit(worker, tool, spec, variant, iters=10):
    t = target_of(spec, variant)
    mods = VARIANTS[variant]
    seed = zlib.crc32(f"{spec['specimen']}/{tool}".encode()) % 9000 + 1 + (10000 if variant == "seed" else 0)
    q = dict(tool=tool, species=spec["species_code"], stage=spec["size_class"], seed=seed, mods=mods)
    ask, best, hist = dict(t), None, []
    t0 = time.time()
    done = lambda e, d: max(abs(e["H"]), abs(e["cd"]), abs(d)) < 0.01 and abs(e["cb"]) < 0.015

    def attempt(ask):
        nonlocal best
        a, meta = worker(**q, ask=ask)
        m = measure(a)
        e = errors(m, t)
        e_dbh = m["dbh"] * t["cd"] / m["cd"] / t["dbh"] - 1  # girth after the final horizontal stretch has to match
        score = abs(e["H"]) + abs(e["cd"]) + 1.5 * abs(e_dbh) + 0.7 * abs(e["cb"])
        hist.append(round(score, 4))
        if best is None or score < best[0]:
            best = (score, a, meta, m, e, dict(ask), e_dbh)
        return m, e, e_dbh

    lim = lambda x: min(1.35, max(0.74, x))
    for i in range(iters):
        m, e, e_dbh = attempt(ask)
        if done(e, e_dbh):
            break
        g = 0.95 if i < 5 else 0.6
        ask = dict(
            H=min(1.6 * t["H"], max(0.6 * t["H"], ask["H"] * lim(t["H"] / m["H"]) ** g)),
            cd=min(2.5 * t["cd"], max(0.4 * t["cd"], ask["cd"] * lim(t["cd"] / max(m["cd"], 0.1)) ** g)),
            dbh=min(2.5 * t["dbh"], max(0.4 * t["dbh"], ask["dbh"] * lim(t["dbh"] / max(m["dbh"], 0.001) * m["cd"] / t["cd"]) ** g)),
            cb=min(0.75 * t["H"], max(0.02 * t["H"], ask["cb"] + 0.8 * g * (t["cb"] - m["cb"]))),
        )
    for _ in range(3):  # last: correct the stem alone, leaving the crown request as it is
        if abs(best[6]) < 0.01:
            break
        attempt(dict(best[5], dbh=best[5]["dbh"] / (1 + best[6])))
    _, a, meta, m, e, ask, _ = best
    sxz, sy = t["cd"] / m["cd"], t["H"] / m["H"]
    b = scale(a, sxz, sy)
    m2 = measure(b)
    r3 = lambda d: {k: round(float(v), 4) for k, v in d.items()}
    mid = f"{spec['specimen']}-{tool}-{variant}"
    info = dict(id=mid, tool=tool, species=spec["species_code"], stage=spec["size_class"], variant=variant, tree_id=spec["tree_id"], seed=seed, target=r3(t), ask=r3(ask), fitted=r3(m), fit_error=r3(e),
                scale=dict(xz=round(sxz, 4), y=round(sy, 4)), final=r3(m2), final_error=r3(errors(m2, t)), iterations=len(hist), history=hist, gen_ms=round(meta["ms"], 1), fit_s=round(time.time() - t0, 2),
                raw=dict(wood_tris=len(a["wood_idx"]), leaves=len(a["card_s"]), leaf_tris=len(a["leaf_idx"])), mats=meta["mats"], params=meta["params"])
    OUT.mkdir(parents=True, exist_ok=True)
    tmsh.write(OUT / f"{mid}.tmsh", b, {k: meta[k] for k in ("tool", "mats", "vpl", "ipl")})
    (OUT / f"{mid}.json").write_text(json.dumps(info))
    return info


def main():
    ap = argparse.ArgumentParser()
    for k in ("tools", "species", "stages", "variants"):
        ap.add_argument("--" + k)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--iters", type=int, default=10)
    o = ap.parse_args()
    pick = lambda s, d: s.split(",") if s else d
    specs = json.loads((ROOT / "results/specimens.json").read_text())
    todo = [(t, s, v) for t in pick(o.tools, TOOLS) for s in specs for v in pick(o.variants, list(VARIANTS))
            if s["species_code"] in pick(o.species, [s["species_code"]]) and s["size_class"] in pick(o.stages, STAGES) and (v == "base" or s["size_class"] == "mature")]
    # slowest generators first, so the last minutes stay parallel
    todo.sort(key=lambda x: ["lpy", "treegen", "sapling", "mtree", "treejs", "eztree", "helios", "seedthree"].index(x[0]))
    local = threading.local()

    def run(job):
        ws = local.__dict__.setdefault("w", {})
        w = ws.get(job[0]) or ws.setdefault(job[0], Worker(job[0]))
        try:
            i = fit(w, *job, iters=o.iters)
            f = i["final_error"]
            print(f"{i['id']:34s} it {i['iterations']:2d}  scale {i['scale']['xz']:.2f} {i['scale']['y']:.2f}  dbh {f['dbh']:+.3f} cb {f['cb']:+.3f}  tris {i['raw']['wood_tris'] + i['raw']['leaf_tris']:7d}  {i['fit_s']}s", flush=True)
            return True
        except Exception as ex:
            ws.pop(job[0], None)
            print("FAILED", job[0], job[1]["specimen"], job[2], str(ex)[-400:], flush=True)
            return False

    with ThreadPoolExecutor(o.jobs) as ex:
        ok = list(ex.map(run, todo))
    print(sum(ok), "of", len(ok), "fitted")
    raise SystemExit(not all(ok))


if __name__ == "__main__":
    main()
