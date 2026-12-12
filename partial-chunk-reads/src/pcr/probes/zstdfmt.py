"""zstd frame parser (RFC 8878): walks the block chain and reads each block's literal Huffman table.

Only headers are needed: frame header, 3-byte block headers (which carry the block size, so blocks can be skipped),
the literals-section header and the Huffman tree description (direct or FSE-compressed weights).
"""

from __future__ import annotations


class _Fwd:  # forward little-endian bit reader
    def __init__(self, b):
        self.v = int.from_bytes(b, "little")
        self.pos = 0

    def peek(self, n):
        return (self.v >> self.pos) & ((1 << n) - 1)

    def read(self, n):
        x = self.peek(n)
        self.pos += n
        return x


def _fse_table(br, max_al, max_sym=255):
    al = br.read(4) + 5
    assert al <= max_al
    remaining = 1 << al
    probs = []
    while remaining > 0 and len(probs) <= max_sym:
        maxv = remaining + 1
        nbits = maxv.bit_length()
        lower = (1 << (nbits - 1)) - 1
        thresh = (1 << nbits) - 1 - maxv
        v = br.peek(nbits)
        if (v & lower) < thresh:
            br.pos += nbits - 1
            v &= lower
        else:
            br.pos += nbits
            if v > lower:
                v -= thresh
        p = v - 1
        remaining -= abs(p)
        probs.append(p)
        if p == 0:
            while True:
                r = br.read(2)
                probs += [0] * r
                if r != 3:
                    break
    nbytes = (br.pos + 7) // 8
    # decoding table
    size = 1 << al
    table_sym = [0] * size
    high = size - 1
    for s, p in enumerate(probs):
        if p == -1:
            table_sym[high] = s
            high -= 1
    step = (size >> 1) + (size >> 3) + 3
    pos = 0
    for s, p in enumerate(probs):
        for _ in range(max(p, 0)):
            table_sym[pos] = s
            pos = (pos + step) & (size - 1)
            while pos > high:
                pos = (pos + step) & (size - 1)
    nxt = [p if p > 0 else 1 for p in probs]
    nb, base = [0] * size, [0] * size
    for i in range(size):
        s = table_sym[i]
        x = nxt[s]
        nxt[s] += 1
        nb[i] = al - (x.bit_length() - 1)
        base[i] = (x << nb[i]) - size
    return al, table_sym, nb, base, nbytes


def _huf_weights(b):
    """Huffman tree description at the start of b -> (weights list incl. the implied last one, bytes used)."""
    hb = b[0]
    if hb >= 128:
        n = hb - 127
        raw = b[1 : 1 + (n + 1) // 2]
        w = []
        for i in range(n):
            byte = raw[i // 2]
            w.append(byte >> 4 if i % 2 == 0 else byte & 15)
        used = 1 + (n + 1) // 2
    else:
        comp = b[1 : 1 + hb]
        br = _Fwd(comp)
        al, sym, nb, base, hdr = _fse_table(br, 6)
        stream = comp[hdr:]
        v = int.from_bytes(stream, "little")
        total = len(stream) * 8
        pos = total - (8 - stream[-1].bit_length()) - 1  # bits below the final 1 marker

        def rd(n):
            nonlocal pos
            pos -= n
            if pos < 0:  # reading past the start: missing bits are zero
                x = (v << (-pos)) & ((1 << n) - 1) if n else 0
                return x
            return (v >> pos) & ((1 << n) - 1)

        s1 = rd(al)
        s2 = rd(al)
        w = []
        while True:
            w.append(sym[s1])
            if pos < nb[s1] and pos < 0 or pos - nb[s1] < 0 and pos <= 0:
                w.append(sym[s2])
                break
            if pos - nb[s1] < 0:
                s1 = base[s1] + rd(nb[s1])
                w.append(sym[s2])
                break
            s1 = base[s1] + rd(nb[s1])
            w.append(sym[s2])
            if pos - nb[s2] < 0:
                s2 = base[s2] + rd(nb[s2])
                w.append(sym[s1])
                break
            s2 = base[s2] + rd(nb[s2])
        used = 1 + hb
    tot = sum((1 << (x - 1)) for x in w if x)
    nxt = 1 << tot.bit_length()
    last = (nxt - tot).bit_length()  # implied weight of the last symbol
    return w + [last], used


def frame_header(b):
    assert b[:4] == b"\x28\xb5\x2f\xfd", "not a zstd frame"
    fhd = b[4]
    fcs, single, dictid = fhd >> 6, (fhd >> 5) & 1, fhd & 3
    p = 5 + (0 if single else 1) + (0, 1, 2, 4)[dictid]
    n = (1 if single else 0, 2, 4, 8)[fcs]
    size = int.from_bytes(b[p : p + n], "little") + (256 if fcs == 1 else 0) if n else None
    return p + n, size, bool(fhd & 4)


def walk(read, total, probe=400):
    """Generator over blocks.  read(off, n) -> bytes.  Yields dicts with type, offsets and, for compressed blocks,
    the literal section type and the set of byte values the literal Huffman table can produce."""
    head = read(0, 18)
    off, content_size, _ = frame_header(head)
    prev = None
    while True:
        b = read(off, probe)
        h = int.from_bytes(b[:3], "little")
        last, btype, bsize = h & 1, (h >> 1) & 3, h >> 3
        info = dict(off=off, type=("raw", "rle", "compressed")[btype], size=bsize if btype != 1 else 1)
        if btype == 2:
            c = b[3:]
            lt, sf = c[0] & 3, (c[0] >> 2) & 3
            if lt < 2:
                hl = (1, 2, 1, 3)[sf]
                regen = int.from_bytes(c[:hl], "little") >> (3 if hl == 1 else 4)
                info.update(lit=("raw", "rle")[lt], lit_off=off + 3 + hl, lit_len=regen if lt == 0 else 1)
            else:
                hl = (3, 3, 4, 5)[sf]
                if lt == 2:
                    w, used = _huf_weights(c[hl:])
                    prev = frozenset(i for i, x in enumerate(w) if x)
                    info.update(table_bytes=used)
                info.update(lit=("huffman", "treeless")[lt - 2], symbols=prev)
        yield info
        off += 3 + info["size"]
        if last or off >= total:
            return
