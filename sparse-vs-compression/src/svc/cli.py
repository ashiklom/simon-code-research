"""svc command line: data, entropy, bench, summarize (and later phases)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results"


def cmd_data(args):
    from . import data as D

    names = args.datasets or D.all_names()
    for n in names:
        if (D.DATA / f"{n}.npy").exists() and not args.force:
            continue
        t = time.time()
        try:
            a, m = D.generate(n)
        except Exception as e:
            print(f"{n}: FAILED {type(e).__name__}: {e}")
            continue
        D.save(n, a, m)
        print(f"{n}: {a.shape} {a.dtype} {a.nbytes / 2**20:.1f} MiB ({time.time() - t:.0f} s)")


def cmd_entropy(args):
    import numpy as np

    from . import data as D
    from .entropy import floors

    out = {}
    path = RESULTS / "floors.json"
    if path.exists():
        out = json.loads(path.read_text())
    for n in args.datasets or D.available():
        if n in out and not args.force:
            continue
        a, meta = D.load(n)
        bg = meta["background"]
        f = floors(a, float("nan") if bg is None else bg)
        out[n] = f
        m = f["mask"]
        print(f"{n:30s} value frac {m['value_frac']:.4f}  mask bytes: h0 {m['h0_bytes']:.0f} ctx-s {m['ctx_space_bytes']:.0f} "
              f"ctx-st {m.get('ctx_spacetime_bytes', np.nan):.0f} kt-st {m.get('kt_spacetime_bytes', np.nan):.0f}  values h0 "
              f"{f['values']['h0_bytes']:.0f} bytewise {f['values']['h0_bytewise_bytes']:.0f} distinct {f['values']['distinct']}")
    RESULTS.mkdir(exist_ok=True)
    path.write_text(json.dumps(dict(sorted(out.items())), indent=1))


def cmd_bench(args):
    from . import data as D
    from .bench import pin, run_dataset

    names = args.datasets or D.available()
    if args.workers > 1 and len(names) > 1:
        # one subprocess per dataset, each pinned to its own core (core 0 is left for the system)
        cpus = list(range(1, 1 + args.workers))
        names = sorted(names, key=lambda n: -(D.DATA / f"{n}.npy").stat().st_size)
        running: dict[int, subprocess.Popen] = {}
        logdir = RESULTS / "raw" / "logs"
        logdir.mkdir(parents=True, exist_ok=True)
        while names or running:
            for c in cpus:
                p = running.get(c)
                if p is not None and p.poll() is not None:
                    del running[c]
                if c not in running and names:
                    n = names.pop(0)
                    cmd = [sys.executable, "-m", "svc.cli", "bench", "--workers", "1", "--cpu", str(c), "--datasets", n]
                    if args.only:
                        cmd += ["--only", *args.only]
                    if args.no_components:
                        cmd += ["--no-components"]
                    running[c] = subprocess.Popen(cmd, stdout=open(logdir / f"{n}.log", "a"), stderr=subprocess.STDOUT)
                    print(f"cpu {c}: {n}", flush=True)
            time.sleep(2)
        return
    pin(args.cpu)
    for n in names:
        print(f"== {n}", flush=True)
        run_dataset(n, only=set(args.only) if args.only else None, components=not args.no_components)


def cmd_lossy(args):
    from .bench import pin
    from .lossy import main

    pin(args.cpu)
    main(args.datasets)


def cmd_access(args):
    from .access import main
    from .bench import pin

    pin(args.cpu)
    main(args.datasets)


def cmd_summarize(args):
    from .summarize import main

    main()


def main(argv=None):
    p = argparse.ArgumentParser(prog="svc")
    sp = p.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("data", help="generate / download datasets into data/")
    s.add_argument("--datasets", nargs="*")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_data)
    s = sp.add_parser("entropy", help="mask and value entropy floors -> results/floors.json")
    s.add_argument("--datasets", nargs="*")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_entropy)
    s = sp.add_parser("bench", help="run every representation and component (resumable)")
    s.add_argument("--datasets", nargs="*")
    s.add_argument("--only", nargs="*")
    s.add_argument("--workers", type=int, default=3)
    s.add_argument("--cpu", type=int)
    s.add_argument("--no-components", action="store_true")
    s.set_defaults(fn=cmd_bench)
    s = sp.add_parser("lossy", help="phase 5: lossy compression that keeps zeros exact -> results/raw/lossy.jsonl")
    s.add_argument("--datasets", nargs="*")
    s.add_argument("--cpu", type=int)
    s.set_defaults(fn=cmd_lossy)
    s = sp.add_parser("access", help="phase 6: read costs (full, stats, one step, one box) -> results/raw/access.jsonl")
    s.add_argument("--datasets", nargs="*")
    s.add_argument("--cpu", type=int)
    s.set_defaults(fn=cmd_access)
    s = sp.add_parser("summarize", help="results/*.csv and site/public/data/*.json")
    s.set_defaults(fn=cmd_summarize)
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
