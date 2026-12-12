"""Instrumented byte-range store and the read policy used by every partial reader.

A `RangeStore` stands in for one object in an object store (one compressed chunk).  Every `get` is one HTTP range
request and is logged.  `Reader` adds the client-side policy:

* a speculative first read of `first` bytes from offset 0 (as COG readers do for the header);
* later reads fetch only the bytes that are not cached yet;
* `fetch_many` coalesces ranges whose gap is below `gap` bytes into one request, and counts all requests of one
  call as a single *round* (they can be issued concurrently).

The object's total size is assumed known for free (it is in the chunk index / object listing).
"""

from __future__ import annotations

import bisect


class RangeStore:
    def __init__(self, blob: bytes):
        self.blob = blob
        self.size = len(blob)
        self.log = []  # (offset, length, round)
        self.round = 0

    def get(self, off: int, n: int, new_round=True) -> bytes:
        off = max(0, off)
        n = min(n, self.size - off)
        if n <= 0:
            return b""
        if new_round:
            self.round += 1
        self.log.append((off, n, self.round))
        return self.blob[off : off + n]

    # ---- accounting
    @property
    def requests(self):
        return len(self.log)

    @property
    def rounds(self):
        return len({r for _, _, r in self.log})

    @property
    def bytes_read(self):
        return sum(n for _, n, _ in self.log)

    def reset(self):
        self.log = []
        self.round = 0


class Reader:
    """Caching reader over a RangeStore."""

    def __init__(self, store: RangeStore, first=16384, gap=4096):
        self.store = store
        self.size = store.size
        self.gap = gap
        self.segs = []  # sorted, non-overlapping (off, bytes)
        if first:
            self._add(0, store.get(0, min(first, self.size)))

    def _add(self, off, data):
        if not data:
            return
        segs = self.segs
        i = bisect.bisect_left(segs, (off,))
        segs.insert(i, (off, data))
        # merge neighbours that touch or overlap
        out = []
        for o, d in segs:
            if out and o <= out[-1][0] + len(out[-1][1]):
                po, pd = out[-1]
                if o + len(d) > po + len(pd):
                    out[-1] = (po, pd + d[po + len(pd) - o :])
            else:
                out.append((o, d))
        self.segs = out

    def _missing(self, off, n):
        end = off + n
        miss = []
        pos = off
        for o, d in self.segs:
            e = o + len(d)
            if e <= pos:
                continue
            if o >= end:
                break
            if o > pos:
                miss.append((pos, o - pos))
            pos = max(pos, e)
        if pos < end:
            miss.append((pos, end - pos))
        return miss

    def _slice(self, off, n):
        for o, d in self.segs:
            if o <= off and off + n <= o + len(d):
                return d[off - o : off - o + n]
        raise KeyError((off, n))

    def have(self, off, n):
        n = min(n, self.size - off)
        return not self._missing(off, n)

    def fetch_many(self, ranges):
        """Make all ranges available with as few requests as possible (one round)."""
        miss = []
        for off, n in ranges:
            n = min(n, self.size - off)
            if n > 0:
                miss += self._missing(off, n)
        if not miss:
            return
        miss.sort()
        merged = [list(miss[0])]
        for o, n in miss[1:]:
            last = merged[-1]
            if o <= last[0] + last[1] + self.gap:
                last[1] = max(last[1], o + n - last[0])
            else:
                merged.append([o, n])
        first = True
        for o, n in merged:
            self._add(o, self.store.get(o, n, new_round=first))
            first = False

    def read(self, off, n):
        n = min(n, self.size - off)
        if n <= 0:
            return b""
        self.fetch_many([(off, n)])
        return self._slice(off, n)

    def read_all(self):
        return self.read(0, self.size)


# ---- latency model -------------------------------------------------------------------------------------------

PROFILES = {
    # round-trip (time to first byte) in seconds, throughput in bytes / second
    "in-region": dict(rtt=0.020, bps=100e6),
    "remote": dict(rtt=0.080, bps=12.5e6),
}


def model_time(log, profile):
    """Wall time of a request log: requests of one round are concurrent, rounds are sequential."""
    p = PROFILES[profile]
    rounds = {}
    for _, n, r in log:
        rounds.setdefault(r, []).append(n)
    return sum(p["rtt"] + sum(ns) / p["bps"] for ns in rounds.values())
