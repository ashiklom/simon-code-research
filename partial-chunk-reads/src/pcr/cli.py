from __future__ import annotations

import argparse
import os


def main():
    ap = argparse.ArgumentParser(prog="pcr")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("data")
    d.add_argument("names", nargs="*")
    b = sub.add_parser("bench")
    b.add_argument("--datasets", nargs="*")
    b.add_argument("--sizes", nargs="*", default=["small", "large", "tiles"])
    b.add_argument("--cpu", type=int, default=None)
    sub.add_parser("summarize")
    sub.add_parser("stacks")
    for name in ("pyramid", "precision", "eof"):
        sub.add_parser(name)
    sub.add_parser("extra")
    li = sub.add_parser("lit")
    li.add_argument("--only", nargs="*", help="sections to re-run: agg zpyr zlib placement plan")
    n = sub.add_parser("netcheck")
    n.add_argument("args", nargs="+")
    a = ap.parse_args()
    if a.cmd == "data":
        from . import data

        data.build(a.names or None)
    elif a.cmd == "bench":
        if a.cpu is not None:
            os.sched_setaffinity(0, {a.cpu})
        from . import bench, data

        for name in a.datasets or data.available():
            for size in a.sizes:
                print(f"{name} [{size}]", flush=True)
                bench.run_tiles(name) if size == "tiles" else bench.run_dataset(name, size)
    elif a.cmd == "summarize":
        from . import summarize

        summarize.main()
    elif a.cmd == "extra":
        os.sched_setaffinity(0, {0})
        from . import extra

        extra.main()
    elif a.cmd == "lit":
        os.sched_setaffinity(0, {0})
        from . import lit

        lit.main(a.only)
    elif a.cmd == "netcheck":
        from . import netcheck

        netcheck.main(a.args)
    elif a.cmd == "stacks":
        from . import data

        data.build_stacks()
    elif a.cmd in ("pyramid", "precision", "eof"):
        os.sched_setaffinity(0, {0})
        import importlib

        importlib.import_module(f"pcr.{a.cmd}").main()
