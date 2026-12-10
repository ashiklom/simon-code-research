"""The in-memory quantizers used in the benchmark are bit-identical to NCO's ncks (the reference implementation)."""
import subprocess

import netCDF4
import numpy as np
import pytest

import imagecodecs as ic
from cx._dgr import dgr


@pytest.mark.parametrize("alg", ["dgr", "gbr", "btg"])
@pytest.mark.parametrize("nsd", [2, 3, 5])
def test_matches_ncks(tmp_path, alg, nsd):
    rng = np.random.default_rng(0)
    a = (280 + 15 * rng.standard_normal(50000)).astype("f4")
    a[::7] *= 1e-3
    a[::11] *= -1
    with netCDF4.Dataset(tmp_path / "in.nc", "w") as n:
        n.createDimension("x", a.size)
        n.createVariable("v", "f4", ("x",))[:] = a
    subprocess.run(["ncks", "-O", "-7", "-h", f"--qnt_alg={alg}", "--qnt", f"default={nsd}", str(tmp_path / "in.nc"), str(tmp_path / "out.nc")], check=True, capture_output=True)
    with netCDF4.Dataset(tmp_path / "out.nc") as n:
        ref = np.asarray(n["v"][:])
    ours = {"dgr": lambda: dgr(a, nsd), "gbr": lambda: ic.quantize_encode(a, "gbr", nsd), "btg": lambda: ic.quantize_encode(a, "bitgroom", nsd)}[alg]()
    assert np.array_equal(ref.view("u4"), ours.view("u4"))
