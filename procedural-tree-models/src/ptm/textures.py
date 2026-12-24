"""Collect every texture into data/tex/*.webp: the shared set, then each tool's own.

Shared bark is Poly Haven (CC0), colour-graded per species; shared leaves are drawn by foliage.py.
"""
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

from . import foliage

ROOT = Path(__file__).resolve().parents[2]
POOL, JOBS = ThreadPoolExecutor(4), []
OUT, RAW = ROOT / "data/tex", ROOT / "data/raw/polyhaven"
SITE = ROOT / ".pixi/envs/default/lib/python3.13/site-packages/pyhelios/assets/build/plugins/weberpenntree"
EZ = ROOT / "node_modules/@dgreenheck/ez-tree/src/lib/assets"
TJ = ROOT / "node_modules/@casmo/tree.js/dist/textures/realistic"
ST = ROOT / "tools/seedthree/assets"
SAP = ROOT / "tools/sapling"

# species: Poly Haven asset, tile width in metres, target mean colour, share of original colour kept, contrast
BARK = {
    "ACPL": ("japanese_camphor_bark", 1.1, (112, 102, 90), 0.25, 1.25),
    "ACRU": ("bark_willow_02", 1.2, (110, 103, 95), 0.25, 0.9),
    "QUPA": ("trident_maple_bark", 1.3, (104, 98, 90), 0.25, 1.35),
    "QURU": ("tree_bark_03", 0.9, (98, 92, 84), 0.10, 0.95),
    "GLTR": ("chinese_hackberry_bark", 1.5, (112, 104, 94), 0.35, 1.3),
    "PIST": ("pine_bark", 1.6, (92, 82, 74), 0.35, 1.0),
}


def save(im, name, size=1024, q=82):
    JOBS.append(POOL.submit(_save, im, name, size, q))


def _save(im, name, size, q):
    im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
    if max(im.size) > size:
        k = size / max(im.size)
        im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    p = OUT / f"{name}.webp"
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p, quality=q, method=4, exact=True)


def polyhaven(asset, kind, suffix):
    p = RAW / f"{asset}_{suffix}_1k.jpg"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(f"https://dl.polyhaven.org/file/ph-assets/Textures/jpg/1k/{asset}/{p.name}", headers={"User-Agent": "Mozilla/5.0"})
        p.write_bytes(urllib.request.urlopen(req, timeout=60).read())
    return Image.open(p)


def grade(im, mean, keep, contrast):
    a = np.asarray(im.convert("RGB")).astype(np.float32)
    lum = a @ [0.3, 0.59, 0.11]
    k = 1 + contrast * (lum / lum.mean() - 1)
    k = k * (1 / np.maximum(k.mean(), 1e-3))
    chroma = a / np.maximum(lum[..., None], 1)
    chroma = 1 + keep * (chroma - 1)
    return Image.fromarray(np.clip(np.array(mean) * k[..., None] * chroma, 0, 255).astype(np.uint8))


def main():
    info = {}
    for sp, (asset, tile, mean, keep, con) in BARK.items():
        save(grade(polyhaven(asset, "Diffuse", "diff"), mean, keep, con), f"shared/bark_{sp}", q=76)
        save(polyhaven(asset, "nor_gl", "nor_gl"), f"shared/bark_{sp}_n", q=76)
        im = foliage.atlas(sp)
        cover = float((np.asarray(im)[..., 3] > 100).mean())
        save(im, f"shared/leaf_{sp}", q=86)
        info[sp] = dict(bark=asset, tile=tile, leaf_cover=round(cover, 4))
    (ROOT / "src/ptm/shared_textures.json").write_text(json.dumps(info, indent=1) + "\n")

    for b in ("oak", "birch", "pine", "willow"):
        save(Image.open(EZ / f"bark/{b}_color_1k.jpg"), f"eztree/bark_{b}", q=76)
        save(Image.open(EZ / f"bark/{b}_normal_1k.jpg"), f"eztree/bark_{b}_n", q=76)
    for l in ("ash", "aspen", "oak", "pine"):
        save(Image.open(EZ / f"leaves/{l}_color.png"), f"eztree/leaf_{l}")
    for b in ("norway_maple", "english_oak", "european_ash", "red_maple", "white_oak", "pine"):
        save(Image.open(ST / f"bark/{b}_albedo.png"), f"seedthree/{b}", q=76)
        save(Image.open(ST / f"bark/{b}_normal.png"), f"seedthree/{b}_n", q=76)
        leaf = "pine_needle" if b == "pine" else b + "_single"
        save(Image.open(ST / f"leaves/{leaf}_albedo.png"), f"seedthree/{leaf}")
        for f in [*(ST / "bark").glob(f"{b}_*.png"), *(ST / "leaves").glob(f"{leaf}_*.png")]:  # the full set, for the playground
            if f.stem.rsplit("_", 1)[1] in ("albedo", "normal", "roughness", "translucency"):
                save(Image.open(f), f"play-seedthree/{f.parent.name}/{f.stem}", q=72)
    for b in ("bark", "bark-plated"):
        save(Image.open(TJ / f"{b}.png"), f"treejs/{b}", q=80)
        save(Image.open(TJ / f"{b}-normal.png"), f"treejs/{b}_n", q=80)
    for l in ("leaf-compound", "leaf-lobed", "leaf-palmate", "needles"):
        save(Image.open(TJ / f"{l}.png"), f"treejs/{l}")
    for b in ("furrowed", "oak", "maple", "pine"):
        save(Image.open(SAP / f"bark_textures/{b}.jpg"), f"sapling/bark_{b}", q=76)
        save(Image.open(SAP / f"bark_textures/{b}_normal.jpg"), f"sapling/bark_{b}_n", q=76)
    for l in ("norway_maple_cluster", "black_oak_cluster", "black_tupelo_cluster", "sugar_maple_cluster"):
        save(Image.open(SAP / f"leaf_textures/{l}.png"), f"sapling/leaf_{l}")
    save(Image.open(SITE / "wood/wood2.jpg"), "helios/wood2", q=80)
    for l in ("AspenLeaf", "OakLeaf", "PistachioLeaf", "OliveLeaf"):
        save(Image.open(SITE / f"leaves/{l}.png"), f"helios/{l}")

    # Flat stand-ins for generators that ship no textures: L-Py cards get a plain pointed leaf shape
    n = 256
    y, x = np.mgrid[0:n, 0:n] / (n - 1)
    w = 0.40 * np.sin(np.pi * np.clip(1 - y, 0, 1) ** 0.8) ** 0.9
    a = (np.abs(x - 0.5) < w).astype(np.uint8) * 255
    save(Image.fromarray(np.dstack([np.full((n, n, 3), 255, np.uint8), a]), "RGBA"), "plain/leaf")
    for j in JOBS:
        j.result()
    tot = sum(p.stat().st_size for p in OUT.rglob("*.webp"))
    print(len(list(OUT.rglob("*.webp"))), "textures", round(tot / 1e6, 1), "MB", file=sys.stderr)


if __name__ == "__main__":
    main()
