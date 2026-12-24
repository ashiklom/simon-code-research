"""Draw the shared leaf-spray textures (one 2x2 atlas of sprays per species). Original artwork, CC0.

Each spray is a twig growing up from the bottom centre of its cell. Leaf outlines are drawn from a few
landmark points per species, then shaded with veins, a light/dark half and per-leaf colour variation.
"""
import colorsys
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import uniform_filter

SS, CELL = 3, 512


def mirror(right):
    """Close an outline from its right half (base to tip, x >= 0)."""
    return right + [(-x, y) for x, y in reversed(right) if x > 1e-6]


def lobed(lobes, sinus, base=0.0, teeth=2, bristle=0.02):
    """Pinnately lobed oak leaf: lobes = [(y, x reach, tilt)], sinus = depth to which the blade is cut."""
    pts = [(0.0, base), (0.05, base + 0.03)]
    prev = base
    for i, (y, x, tilt) in enumerate(lobes):
        w = 0.055 * (1 - 0.25 * i / len(lobes))
        cut = sinus * (0.6 + 0.4 * math.sin(math.pi * (i + 0.5) / len(lobes)))
        pts.append((cut, (prev + y) / 2 - 0.015))
        tx, ty = x, y + tilt
        pts += [(cut + (tx - cut) * 0.55, y - w + tilt * 0.35), (tx * 0.86, ty - w * 0.75), (tx + bristle, ty - w * 0.35), (tx * 0.90, ty + w * 0.05), (tx * 0.97, ty + w * 0.75 + bristle), (cut + (tx - cut) * 0.45, y + w * 0.9 + tilt * 0.5)]
        prev = y + 0.06
    pts += [(sinus * 0.55, prev + 0.03), (0.09, 0.93), (0.045, 0.94), (0.0, 1.0)]
    return mirror(pts)


def palmate(lobes, cuts, base=(0.10, 0.02)):
    """Maple leaf: lobes = [(tip x, tip y, half-width, teeth)], cuts = sinus points between them (right half, bottom up)."""
    pts = [(0.0, 0.06), base]
    for (tx, ty, w, teeth), cut in zip(lobes, cuts + [None]):
        ox, oy = 0.0, 0.18
        dx, dy = tx - ox, ty - oy
        L = math.hypot(dx, dy)
        ux, uy = dx / L, dy / L
        nx, ny = uy, -ux  # to the right/below of the lobe axis
        P = lambda f, s: (ox + dx * f + nx * s, oy + dy * f + ny * s)
        if tx == 0:
            pts += [P(0.55, w)] + ([P(0.70, w * 1.15), P(0.74, w * 0.6)] if teeth else []) + [P(0.86, w * 0.45), (0.0, ty)]
        else:
            pts += [P(0.62, w)] + ([P(0.76, w * 1.1), P(0.79, w * 0.55)] if teeth else [P(0.82, w * 0.55)]) + [(tx, ty)]
            pts += ([P(0.80, -w * 0.5), P(0.76, -w * 1.05)] if teeth else [P(0.84, -w * 0.5)]) + [P(0.62, -w * 0.85), cut]
    return mirror(pts)


LEAF = {
    "ACPL": palmate([(0.36, 0.10, 0.07, 1), (0.60, 0.50, 0.11, 1), (0.0, 1.0, 0.13, 1)], [(0.27, 0.27), (0.20, 0.55)], base=(0.14, 0.00)),
    "ACRU": palmate([(0.26, 0.17, 0.05, 0), (0.42, 0.62, 0.12, 1), (0.0, 1.0, 0.14, 1)], [(0.25, 0.32), (0.17, 0.62)], base=(0.13, 0.04)),
    "QUPA": lobed([(0.26, 0.27, 0.03), (0.50, 0.42, 0.06), (0.73, 0.28, 0.09)], 0.055),
    "QURU": lobed([(0.20, 0.17, 0.05), (0.38, 0.29, 0.07), (0.57, 0.33, 0.08), (0.75, 0.22, 0.08)], 0.16),
}
COLOR = {"ACPL": (52, 88, 34), "ACRU": (72, 110, 46), "QUPA": (56, 94, 34), "QURU": (54, 88, 32), "GLTR": (104, 138, 52), "PIST": (62, 98, 74)}
TWIG = {"ACPL": (92, 80, 62), "ACRU": (124, 66, 50), "QUPA": (92, 78, 60), "QURU": (96, 78, 60), "GLTR": (98, 84, 60), "PIST": (112, 98, 76)}


class Spray:
    def __init__(self, sp, rng):
        self.sp, self.rng, self.n = sp, rng, CELL * SS
        self.im = Image.new("RGBA", (self.n, self.n), (*COLOR[sp], 0))
        self.d = ImageDraw.Draw(self.im)

    def px(self, p):
        return (self.n * (0.5 + p[0]), self.n * (1 - p[1]))

    def tone(self, k=1.0):
        h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in COLOR[self.sp]))
        r = self.rng
        c = colorsys.hls_to_rgb(h + r.normal(0, 0.012), float(np.clip(l * k * r.uniform(0.82, 1.22), 0, 1)), float(np.clip(s * r.uniform(0.85, 1.1), 0, 1)))
        return tuple(int(255 * v) for v in c)

    def line(self, a, b, w, c):
        self.d.line([self.px(a), self.px(b)], fill=(*c, 255), width=max(1, int(w * self.n)))

    def leaf(self, base, ang, size, squash=1.0, petiole=0.0):
        """ang: direction of the midrib from vertical, radians, clockwise."""
        ca, sa = math.cos(ang), math.sin(ang)
        T = lambda x, y: (base[0] + size * (x * squash * ca + y * sa), base[1] + size * (-x * squash * sa + y * ca))
        out = LEAF[self.sp]
        c = self.tone()
        lighter, darker = (tuple(int(min(255, v * f)) for v in c) for f in (1.13, 0.84))
        if petiole:
            self.line((base[0] - petiole * sa, base[1] - petiole * ca), T(0, 0.08), 0.0045, TWIG[self.sp])
        self.d.polygon([self.px(T(x, y)) for x, y in out], fill=(*c, 255))
        self.d.polygon([self.px(T(x, y)) for x, y in out if x >= -1e-6], fill=(*lighter, 255))
        vein = tuple(int(min(255, v * 1.42 + 14)) for v in c)
        self.line(T(0, 0.06), T(0, 0.95), 0.0042, vein)
        if self.sp in ("ACPL", "ACRU"):
            tips = [(0.36, 0.10), (0.60, 0.50)] if self.sp == "ACPL" else [(0.26, 0.17), (0.42, 0.62)]
            for x, y in tips:
                for s in (-1, 1):
                    self.line(T(0, 0.12), T(s * x * 0.88, 0.12 + (y - 0.12) * 0.88), 0.0032, vein)
            for y in (0.42, 0.58, 0.72):
                for s in (-1, 1):
                    self.line(T(0, y), T(s * 0.10, y + 0.10), 0.0018, vein)
        else:
            for i in range(4):
                y = 0.18 + 0.17 * i
                for s in (-1, 1):
                    self.line(T(0, y), T(s * 0.24, y + 0.14), 0.0024, vein)

    def finish(self):
        return self.im


def broadleaf(sp, rng):
    s = Spray(sp, rng)
    opp = sp in ("ACPL", "ACRU")
    size = {"ACPL": 0.36, "ACRU": 0.31, "QUPA": 0.35, "QURU": 0.42}[sp]
    # a main twig with side shoots; leaves cluster toward the tips
    shoots = [((0.0, 0.0), rng.normal(0, 0.06), 0.70)]
    for i, side in enumerate(rng.permutation([-1, 1, -1, 1])[: 3 if sp != "QURU" else 2]):
        y = 0.12 + 0.15 * i + rng.uniform(-0.02, 0.02)
        shoots.append(((shoots[0][1] * y, y), side * rng.uniform(0.65, 0.95), rng.uniform(0.34, 0.46) * (1 - 0.12 * i)))
    jobs = []
    for (bx, by), a, L in shoots:
        tip = (bx + L * math.sin(a), by + L * math.cos(a))
        s.line((bx, by), tip, 0.010 if a == shoots[0][1] else 0.007, TWIG[sp])
        k = max(3, round(L / (0.13 if opp else 0.085)))
        for j in range(k):
            f = 0.25 + 0.75 * (j + 0.6) / k
            p = (bx + L * f * math.sin(a), by + L * f * math.cos(a))
            for sd in ((-1, 1) if opp else ((-1) ** j,)):
                jobs.append((p, a + sd * rng.uniform(0.75, 1.25) * (1.15 - 0.5 * f), size * rng.uniform(0.72, 1.0) * (0.72 if L < 0.6 else 1)))
        jobs.append((tip, a + rng.normal(0, 0.2), size * (0.75 if L < 0.6 else 0.95)))
    rng.shuffle(jobs)
    for p, a, z in jobs:
        # keep the leaf inside the cell so the atlas does not bleed
        for _ in range(6):
            tx, ty = p[0] + z * math.sin(a), p[1] + z * math.cos(a)
            if abs(tx) < 0.485 and 0.01 < ty < 0.985:
                break
            z *= 0.88
        s.leaf(p, a, z, squash=rng.uniform(0.7, 1.0), petiole=0.02)
    return s.finish()


def honeylocust(rng):
    s = Spray("GLTR", rng)
    a0 = rng.normal(0, 0.05)
    s.line((0, 0), (0.55 * math.sin(a0), 0.55), 0.009, TWIG["GLTR"])
    fronds = []
    for i in range(9):
        y = 0.04 + 0.062 * i
        fronds.append(((a0 * y, y), (-1) ** i * rng.uniform(0.75, 1.2) * (1 - 0.045 * i), rng.uniform(0.40, 0.50)))
    fronds.append(((a0 * 0.55, 0.55), a0, 0.42))
    for (bx, by), a, L in fronds:
        bend = rng.uniform(-0.5, 0.5)
        p, n = np.array([bx, by]), 13
        c = s.tone()
        for j in range(n):
            f = (j + 1) / n
            aa = a + bend * f
            q = p + L / n * np.array([math.sin(aa), math.cos(aa)])
            if abs(q[0]) > 0.46 or not 0.02 < q[1] < 0.96:
                break
            s.line(p, q, 0.0035, tuple(int(v * 0.8) for v in c))
            ll = 0.072 * math.sin(math.pi * (0.18 + 0.72 * f)) + 0.012
            for sd in (-1, 1):  # paired leaflets
                b = aa + sd * 1.15
                u, v = np.array([math.sin(b), math.cos(b)]), np.array([math.cos(b), -math.sin(b)])
                pts = [q + u * ll * t + v * w * 0.0125 for t, w in ((0, 0.3), (0.3, 1), (0.7, 0.9), (1, 0.1), (0.7, -0.9), (0.3, -1), (0, -0.3))]
                k = rng.uniform(0.85, 1.2)
                s.d.polygon([s.px(np.clip(x, -0.49, 0.99)) for x in pts], fill=(*(int(min(255, g * k)) for g in c), 255))
            p = q
    return s.finish()


def pine_blades(seed):
    """White pine: four tall strips, each a bundle of near-parallel needles. compose.py fans five strips into a tuft,
    because needles drawn on one flat card blur into a leaf-like blob at normal viewing distance."""
    n = CELL * 2 * SS
    im = Image.new("RGBA", (n, n), (*COLOR["PIST"], 0))
    d = ImageDraw.Draw(im)
    for i in range(4):
        rng = np.random.default_rng([seed, 90, i])
        cx, w = (i + 0.5) * n / 4, n / 4
        for _ in range(46):
            y0 = rng.uniform(0.0, 0.62)
            y1 = min(0.985, y0 + rng.uniform(0.30, 0.55))
            x0 = rng.normal(0, 0.035)
            x1 = np.clip(x0 + rng.normal(0, 0.24), -0.46, 0.46)
            k = rng.uniform(0.70, 1.45)
            d.line([(cx + x0 * w, n * (1 - y0)), (cx + x1 * w, n * (1 - y1))], fill=(*(int(min(255, v * k)) for v in COLOR["PIST"]), 255), width=int(0.034 * w))
        d.line([(cx, n), (cx, n * 0.45)], fill=(*TWIG["PIST"], 255), width=int(0.05 * w))
    return im.resize((CELL * 2, CELL * 2), Image.LANCZOS)


def atlas(sp, seed=7):
    if sp == "PIST":
        return bleed(pine_blades(seed))
    out = Image.new("RGBA", (CELL * 2, CELL * 2))
    for i in range(4):
        rng = np.random.default_rng([seed, i, sorted(COLOR).index(sp)])
        im = honeylocust(rng) if sp == "GLTR" else broadleaf(sp, rng)
        out.paste(im.resize((CELL, CELL), Image.LANCZOS), ((i % 2) * CELL, (i // 2) * CELL))
    return bleed(out)


def bleed(im, passes=6):
    """Spread leaf colour into transparent pixels so mipmaps and bilinear filtering do not darken the edges."""
    a = np.asarray(im).astype(np.float32)
    rgb, al = a[..., :3], a[..., 3:] / 255
    acc, w = rgb * al, al
    for k in range(passes):
        r = 2**k
        f = lambda x: uniform_filter(x, size=(2 * r + 1, 2 * r + 1, 1), mode="nearest")
        b, bw = f(acc), f(w)
        fill = w < 1e-3
        acc, w = np.where(fill, b, acc), np.where(fill, bw, w)
    col = acc / np.maximum(w, 1e-6)
    col = np.where(w > 1e-5, col, rgb[al[..., 0] > 0.5].mean(0))
    return Image.fromarray(np.concatenate([np.clip(np.where(al > 0.5, rgb, col), 0, 255), a[..., 3:]], -1).astype(np.uint8), "RGBA")


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for sp in COLOR:
        im = atlas(sp)
        im.save(out / f"leaf_{sp}.png")
        print(sp, "coverage", round(float((np.asarray(im)[..., 3] > 100).mean()), 3))
