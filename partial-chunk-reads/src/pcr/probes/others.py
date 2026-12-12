"""Probes of LERC2, GRIB2 complex packing, JPEG 2000 (OpenJPEG), JPEG XL, ZFP and SZ3 as they are."""

from __future__ import annotations

import os
import struct
import subprocess
import tempfile

import numpy as np

# =================================================================================================== LERC2


def lerc_encode(a, eb=0.0):
    import imagecodecs

    return imagecodecs.lerc_encode(a, level=float(eb))


def lerc_decode(blob):
    import imagecodecs

    return imagecodecs.lerc_decode(blob)


def lerc_header(reader):
    """Fixed LERC2 header: everything here comes from the first read."""
    b = reader.read(0, 128)
    assert b[:6] == b"Lerc2 ", b[:6]
    p = 6
    ver = struct.unpack_from("<i", b, p)[0]
    p += 4
    if ver >= 3:
        p += 4  # checksum
    names = ["nRows", "nCols"] + (["nDepth"] if ver >= 4 else []) + ["numValidPixel", "microBlockSize", "blobSize", "dataType"]
    h = {"version": ver}
    for n in names:
        h[n] = struct.unpack_from("<i", b, p)[0]
        p += 4
    if ver >= 6:
        h["nBlobsMore"] = struct.unpack_from("<i", b, p)[0]
        p += 4
        h["passNoData"], h["isInt"] = b[p], b[p + 1]
        p += 4
    h["maxZError"], h["zMin"], h["zMax"] = struct.unpack_from("<3d", b, p)
    p += 24
    if ver >= 6:
        p += 16
    h["header_bytes"] = p
    h["n_blocks"] = -(-h["nRows"] // h["microBlockSize"]) * -(-h["nCols"] // h["microBlockSize"])
    return h


# =================================================================================================== GRIB2


def grib_encode(a, packing="grid_complex", decimals=None):
    """One GRIB2 message (regular lat/lon template) with ecCodes.  Floats are packed with `decimals` decimal digits
    (decimal scale factor D), integers exactly."""
    import eccodes as ec

    x = a.astype(np.float64)
    h = ec.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    ec.codes_set(h, "Ni", a.shape[1])
    ec.codes_set(h, "Nj", a.shape[0])
    ec.codes_set(h, "packingType", packing)
    if decimals is None:
        ec.codes_set(h, "bitsPerValue", max(1, int(np.ceil(np.log2(float(x.max() - x.min()) + 1)))))
    else:
        ec.codes_set(h, "decimalScaleFactor", int(decimals))
        rng = float(x.max() - x.min()) * 10**decimals
        ec.codes_set(h, "bitsPerValue", max(1, int(np.ceil(np.log2(rng + 1)))))
    ec.codes_set_values(h, x.ravel())
    m = ec.codes_get_message(h)
    ec.codes_release(h)
    return m


def grib_decode(blob, shape):
    import eccodes as ec

    h = ec.codes_new_from_message(blob)
    v = ec.codes_get_values(h)
    ec.codes_release(h)
    return v.reshape(shape)


def _sm(b):  # GRIB sign-magnitude integer
    v = int.from_bytes(b, "big")
    top = 1 << (8 * len(b) - 1)
    return -(v & (top - 1)) if v & top else v


def _unpack_bits(b, n, width):
    if width == 0:
        return np.zeros(n, np.int64)
    bits = np.unpackbits(np.frombuffer(b, np.uint8), count=n * width).reshape(n, width)
    return bits.astype(np.int64) @ (1 << np.arange(width - 1, -1, -1, dtype=np.int64))


def grib_groups(reader):
    """Group metadata of a complex-packed GRIB2 message (templates 5.2 / 7.2): per group the minimum, an upper bound
    and the number of values, read from the front of section 7 without touching the packed values.
    Returns dict(lo, hi, length, ...) in physical units, or dict(spatial_differencing=True) for template 5.3."""
    b = reader.read(0, 4096)
    assert b[:4] == b"GRIB"
    p = 16
    sec5 = None
    while True:
        b = reader.read(p, 64)
        ln, num = struct.unpack(">IB", b[:5])
        if num == 5:
            sec5 = reader.read(p, ln)
        if num == 7:
            break
        p += ln
    tmpl = struct.unpack(">H", sec5[9:11])[0]
    R = struct.unpack(">f", sec5[11:15])[0]
    E, D, nbits = _sm(sec5[15:17]), _sm(sec5[17:19]), sec5[19]
    out = dict(template=tmpl, R=R, E=E, D=D, nbits=nbits, sec7_off=p, sec7_len=ln)
    if tmpl not in (2, 3):
        return out
    NG = struct.unpack(">I", sec5[31:35])[0]
    wref, wbits = sec5[35], sec5[36]
    lref = struct.unpack(">I", sec5[37:41])[0]
    linc = sec5[41]
    llast = struct.unpack(">I", sec5[42:46])[0]
    lbits = sec5[46]
    q = p + 5
    if tmpl == 3:
        order, nextra = sec5[47], sec5[48]
        q += (order + 1) * nextra
        out["spatial_differencing"] = order
    n1, n2, n3 = -(-NG * nbits // 8), -(-NG * wbits // 8), -(-NG * lbits // 8)
    front = reader.read(q, n1 + n2 + n3)
    refs = _unpack_bits(front[:n1], NG, nbits)
    widths = _unpack_bits(front[n1 : n1 + n2], NG, wbits) + wref
    lengths = _unpack_bits(front[n1 + n2 :], NG, lbits) * linc + lref
    lengths[-1] = llast
    scale = 2.0**E / 10.0**D
    lo = (R + refs * 2.0**E) / 10.0**D
    hi = lo + ((1 << widths) - 1) * scale
    out.update(NG=NG, lo=lo, hi=hi, length=lengths, width=widths, front_bytes=n1 + n2 + n3, data_off=q + n1 + n2 + n3)
    return out


# =================================================================================================== JPEG 2000


def _bin(name):
    import sys

    return os.path.join(os.path.dirname(sys.executable), name)


def _write_pgm(path, a):
    mx = 255 if a.dtype == np.uint8 else 65535
    with open(path, "wb") as f:
        f.write(f"P5\n{a.shape[1]} {a.shape[0]}\n{mx}\n".encode())
        f.write(a.astype(">u2" if mx > 255 else "u1").tobytes())


def _read_pgm(path):
    b = open(path, "rb").read()
    parts = b.split(b"\n", 3)
    w, h = (int(x) for x in parts[1].split())
    mx = int(parts[2])
    return np.frombuffer(parts[3], ">u2" if mx > 255 else "u1").reshape(h, w).astype(np.uint16 if mx > 255 else np.uint8)


def j2k_encode(a, numres=6):
    """Lossless JPEG 2000 codestream (5/3 wavelet) written by stock OpenJPEG (`opj_compress`), with non-default but
    standard options: resolution-major progression (RLCP), one tile-part per resolution (-TP R) and a TLM marker
    in the main header that lists the tile-part lengths.  Input must be uint8 / uint16."""
    assert a.dtype in (np.uint8, np.uint16)
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "x.pgm"), os.path.join(d, "x.j2k")
        _write_pgm(src, a)
        subprocess.run([_bin("opj_compress"), "-i", src, "-o", dst, "-n", str(numres), "-p", "RLCP", "-TP", "R", "-PLT", "-TLM"], check=True, capture_output=True)
        return open(dst, "rb").read()


def j2k_decode(blob, rlevel=0):
    import glymur

    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "x.j2k")
        open(f, "wb").write(blob)
        j = glymur.Jp2k(f)
        return j[:] if rlevel == 0 else j[:: 1 << rlevel, :: 1 << rlevel]


def j2k_index(b):
    """Main header of a codestream prefix -> (offset of first tile-part, tile-part lengths from TLM, numres)."""
    p = 2
    numres, lens = None, []
    while True:
        marker = struct.unpack(">H", b[p : p + 2])[0]
        if marker == 0xFF90:  # SOT: end of main header
            return p, lens, numres
        ln = struct.unpack(">H", b[p + 2 : p + 4])[0]
        seg = b[p + 4 : p + 2 + ln]
        if marker == 0xFF52:  # COD
            numres = seg[5] + 1
        if marker == 0xFF55:  # TLM
            st, sp = (seg[1] >> 4) & 3, (seg[1] >> 6) & 1
            q = 2
            while q < len(seg):
                q += st
                n = 4 if sp else 2
                lens.append(int.from_bytes(seg[q : q + n], "big"))
                q += n
        p += 2 + ln


def j2k_overview(reader, rlevel):
    """Overview at 2^rlevel from a prefix: the TLM index (first read) says where the tile-parts of the needed
    resolutions end; prefix + EOC marker is a stream that stock OpenJPEG decodes at reduced resolution."""
    import glymur

    start, lens, numres = j2k_index(reader.read(0, min(16384, reader.size)))
    end = start + sum(lens[: numres - rlevel])
    blob = reader.read(0, end) + b"\xff\xd9"
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "x.j2k")
        open(f, "wb").write(blob)
        j = glymur.Jp2k(f)
        return j[:] if rlevel == 0 else j[:: 1 << rlevel, :: 1 << rlevel]


# =================================================================================================== JPEG XL


def jxl_encode(a, distance=0.0, progressive=True, effort=5):
    """cjxl on a 16-bit / 8-bit grey image.  distance 0 = lossless (modular); progressive adds the Squeeze transform
    (lossless) or progressive AC (lossy)."""
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "x.pgm"), os.path.join(d, "x.jxl")
        _write_pgm(src, a)
        cmd = [_bin("cjxl"), src, dst, "-d", str(distance), "-e", str(effort), "--quiet"]
        if progressive:
            cmd.append("-p")
        subprocess.run(cmd, check=True, capture_output=True)
        return open(dst, "rb").read()


def jxl_decode(blob, partial=False):
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "x.jxl"), os.path.join(d, "x.pgm")
        open(src, "wb").write(blob)
        cmd = [_bin("djxl"), src, dst, "--quiet"]
        if partial:
            cmd.append("--allow_partial_files")
        r = subprocess.run(cmd, capture_output=True)
        if r.returncode != 0 or not os.path.exists(dst):
            return None
        return _read_pgm(dst)


# =================================================================================================== ZFP


def zfp_encode(a, rate=None, tolerance=None):
    import imagecodecs as ic

    if rate is not None:
        return ic.zfp_encode(a, level=float(rate), mode=ic.ZFP.MODE.RATE)
    return ic.zfp_encode(a, level=float(tolerance), mode=ic.ZFP.MODE.ACCURACY)


def zfp_decode(blob):
    import imagecodecs as ic

    return np.asarray(ic.zfp_decode(blob))


# =================================================================================================== SZ3


def sz3_encode(a, eb):
    import pysz

    c = pysz.szConfig()
    c.errorBoundMode = pysz.szErrorBoundMode.ABS
    c.absErrorBound = float(eb)
    c.cmprAlgo = pysz.szAlgorithm.INTERP_LORENZO
    comp, _ = pysz.sz.compress(np.ascontiguousarray(a), c)
    return comp.tobytes()


def sz3_decode(blob, dtype, shape):
    import pysz

    d, _ = pysz.sz.decompress(np.frombuffer(blob, np.uint8), np.dtype(dtype), shape)
    return np.asarray(d).reshape(shape)
