"""Shared helpers: bit-exact background masks, scatter/gather, byte helpers, file sizes."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np


def uview(a: np.ndarray) -> np.ndarray:
    """Unsigned-integer view of the same bits."""
    return a.view(f"u{a.dtype.itemsize}")


def bg_bits(dtype, bg) -> np.generic:
    return np.array(bg, dtype=dtype).view(f"u{np.dtype(dtype).itemsize}")[()]


def value_mask(a: np.ndarray, bg) -> np.ndarray:
    """True where a cell is NOT the background, compared bit for bit (-0.0 and other NaN payloads count as values)."""
    return uview(a) != bg_bits(a.dtype, bg)


def gather(a: np.ndarray, bg):
    """Row-major linear indices (int64) and values of the non-background cells."""
    flat = a.reshape(-1)
    idx = np.flatnonzero(value_mask(flat, bg))
    return idx, flat[idx]


def scatter(shape, dtype, bg, idx, vals) -> np.ndarray:
    out = np.full(int(np.prod(shape)), bg, dtype=dtype)
    out[idx] = vals
    return out.reshape(shape)


def scatter_mask(mask: np.ndarray, dtype, bg, vals) -> np.ndarray:
    out = np.full(mask.shape, bg, dtype=dtype)
    out[mask] = vals
    return out


def min_uint(maxval: int):
    for t in (np.uint8, np.uint16, np.uint32, np.uint64):
        if maxval <= np.iinfo(t).max:
            return t
    raise ValueError(maxval)


def min_int(maxval: int):
    for t in (np.int8, np.int16, np.int32, np.int64):
        if maxval <= np.iinfo(t).max:
            return t
    raise ValueError(maxval)


def dir_size(p: Path) -> int:
    p = Path(p)
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def fresh(p: Path) -> Path:
    p = Path(p)
    if p.is_dir():
        shutil.rmtree(p)
    elif p.exists():
        p.unlink()
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def workdir() -> Path:
    """Scratch space for file-based formats: tmpfs, so disk speed doesn't enter the timings."""
    base = Path(os.environ.get("SVC_WORK", "/dev/shm/svc")) / str(os.getpid())
    base.mkdir(parents=True, exist_ok=True)
    return base


@dataclass
class Encoded:
    """Result of an encoder. `payload` is bytes or a path; `parts` splits `size` into positions / values / other where the
    format keeps them apart."""

    payload: Any
    size: int
    parts: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)


def enc_bytes(b: bytes, **parts) -> Encoded:
    return Encoded(b, len(b), parts)


def enc_path(p: Path, **parts) -> Encoded:
    return Encoded(p, dir_size(p), parts)


@dataclass
class Rep:
    """One representation of a whole array: dense + codec, chunked, sparse table/format, or a new layout."""

    key: str
    name: str
    family: str  # dense | entropy | chunked | table | tree | maskval | novel
    impl: str
    enc: Callable[[np.ndarray, Any], Encoded]  # (array, background) -> Encoded
    dec: Callable[[Encoded, Any, Any, Any], np.ndarray]  # (Encoded, dtype, shape, background) -> array
    accepts: Callable[[np.ndarray, Any], str | None] = lambda a, bg: None
    note: str = ""
    sparse: bool = False  # stores only the non-background cells (explicitly)
