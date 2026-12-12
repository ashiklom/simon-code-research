"""Check the latency model against real range requests.

  pcr netcheck export <dir>            write encoded chunks + manifest.json (the request log of every method)
  pcr netcheck local <dir>             replay against a local HTTP range server; assert it sees the logged requests
  pcr netcheck replay <dir> <name> <base>   replay against a real store and write results/netcheck.<name>.json
                                       base = https://host/prefix   (plain HTTPS range requests, e.g. CloudFront)
                                            | s3://bucket/prefix    (boto3 get_object with Range; requester pays)

A request log is a list of rounds; the requests of one round are issued concurrently, rounds one after another,
exactly as the model in store.model_time assumes.  Only transfer is timed here (no decoding).
"""

from __future__ import annotations

import json
import os
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import data
from .bench import frange
from .encodings import E
from .store import PROFILES, RangeStore, model_time

RES = Path(__file__).resolve().parents[2] / "results"
DATASETS = ("real_dem_f32", "real_era5_t2m_f32", "real_s2_b04_u16", "real_s2_scl_u8")


def export(out):
    from .extra import _specs

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    man = []
    for name in DATASETS:
        a = data.load(name, "large")
        eb = 1e-3 * frange(a) if a.dtype.kind == "f" else 0.0
        for key, _, uses in _specs(a):
            if not E[key].accepts(a) and key + "-eb" in E:
                key += "-eb"
            if not E[key].accepts(a):
                continue
            blob = E[key].encode(a, eb)
            fn = f"{name}.{key}.bin"
            (out / fn).write_bytes(blob)
            rec = dict(file=fn, dataset=name, codec=key, size=len(blob), methods=[])
            for label, f in uses:
                s = RangeStore(blob)
                try:
                    f(s)
                except Exception as ex:  # noqa: BLE001
                    print("skip", name, key, label, ex)
                    continue
                rounds = {}
                for off, n, r in s.log:
                    rounds.setdefault(r, []).append([off, n])
                rec["methods"].append(dict(label=label, rounds=list(rounds.values()), requests=s.requests, bytes=s.bytes_read,
                                           model={p: model_time(s.log, p) for p in PROFILES}))
            rec["methods"].append(dict(label="full read", rounds=[[[0, len(blob)]]], requests=1, bytes=len(blob), model={p: PROFILES[p]["rtt"] + len(blob) / PROFILES[p]["bps"] for p in PROFILES}))
            man.append(rec)
            print(fn, len(blob), len(rec["methods"]), flush=True)
    (out / "manifest.json").write_text(json.dumps(man))
    tot = sum(m["size"] for m in man)
    print(f"{len(man)} objects, {tot / 1e6:.1f} MB")


# ---- back ends: fetch(file, off, n) -> bytes ------------------------------------------------------------------------------


def http_fetcher(base):
    import urllib3

    pool = urllib3.PoolManager(maxsize=32, retries=urllib3.Retry(3, backoff_factor=0.5, status_forcelist=[500, 502, 503]))

    def fetch(fn, off, n):
        r = pool.request("GET", f"{base.rstrip('/')}/{fn}", headers={"Range": f"bytes={off}-{off + n - 1}"})
        if r.status not in (200, 206):
            raise RuntimeError(f"HTTP {r.status} for {fn} [{off}, {n}]: {r.data[:80]!r}")
        return r.data

    return fetch


def s3_fetcher(base, profile=None):
    import boto3
    from botocore.config import Config

    bucket, _, prefix = base[5:].partition("/")
    cl = boto3.Session(profile_name=profile).client("s3", config=Config(max_pool_connections=32))

    def fetch(fn, off, n):
        return cl.get_object(Bucket=bucket, Key=f"{prefix.rstrip('/')}/{fn}", Range=f"bytes={off}-{off + n - 1}", RequestPayer="requester")["Body"].read()

    return fetch


def run_rounds(fetch, fn, rounds, pool):
    t = time.perf_counter()
    got = 0
    for rd in rounds:
        got += sum(len(b) for b in pool.map(lambda r: fetch(fn, r[0], r[1]), rd))
    return time.perf_counter() - t, got


def replay(d, name, base, reps=5, pause=0.0, max_requests=400):
    man = json.loads((Path(d) / "manifest.json").read_text())
    fetch = s3_fetcher(base, os.environ.get("PCR_S3_PROFILE")) if base.startswith("s3://") else http_fetcher(base)
    out = []
    with ThreadPoolExecutor(16) as pool:
        fetch(man[0]["file"], 0, 16)  # warm the connection
        for obj in man:
            for m in obj["methods"]:
                if m["requests"] > max_requests:
                    continue
                ts = []
                for _ in range(reps):
                    t, got = run_rounds(fetch, obj["file"], m["rounds"], pool)
                    assert got == m["bytes"], (obj["file"], m["label"], got, m["bytes"])
                    ts.append(t)
                    time.sleep(pause)
                out.append(dict(file=obj["file"], dataset=obj["dataset"], codec=obj["codec"], size=obj["size"], label=m["label"], requests=m["requests"], rounds=len(m["rounds"]), bytes=m["bytes"],
                                model=m["model"], measured_median=statistics.median(ts), measured_min=min(ts), measured_max=max(ts)))
                print(f"{obj['file']:44s} {m['label'][:44]:44s} req {m['requests']:4d}  {statistics.median(ts) * 1000:8.1f} ms", flush=True)
    RES.mkdir(exist_ok=True)
    (RES / f"netcheck.{name}.json").write_text(json.dumps(dict(base_kind="s3" if base.startswith("s3://") else "https", reps=reps, rows=out), indent=1))


# ---- local range server: verifies that what the model counts is what a server sees -------------------------------------------


def local(d):
    d = Path(d)
    seen = []
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            fn = self.path.lstrip("/")
            a, b = self.headers["Range"].split("=")[1].split("-")
            a, b = int(a), int(b)
            with open(d / fn, "rb") as f:
                f.seek(a)
                body = f.read(b - a + 1)
            with lock:
                seen.append((fn, a, len(body)))
            self.send_response(206)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    fetch = http_fetcher(f"http://127.0.0.1:{srv.server_address[1]}")
    man = json.loads((d / "manifest.json").read_text())
    n = 0
    with ThreadPoolExecutor(16) as pool:
        for obj in man:
            for m in obj["methods"]:
                seen.clear()
                _, got = run_rounds(fetch, obj["file"], m["rounds"], pool)
                want = sorted((obj["file"], o, k) for rd in m["rounds"] for o, k in rd)
                assert sorted(seen) == want and got == m["bytes"] and len(seen) == m["requests"], (obj["file"], m["label"])
                n += 1
    srv.shutdown()
    print(f"local range server saw exactly the logged requests for {n} method logs over {len(man)} objects")


def main(args):
    if args[0] == "export":
        export(args[1])
    elif args[0] == "local":
        local(args[1])
    elif args[0] == "replay":
        replay(args[1], args[2], args[3], *(int(x) for x in args[4:5]))
