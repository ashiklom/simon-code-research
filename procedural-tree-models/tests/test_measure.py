import numpy as np
import pytest

from ptm import measure as m


def cylinder(r, h, n=24, x=0.0):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ring = np.stack([x + r * np.cos(a), np.zeros(n), r * np.sin(a)], 1)
    pos = np.concatenate([ring, ring + [0, h, 0]])
    i, j = np.arange(n), (np.arange(n) + 1) % n
    return pos, np.concatenate([np.stack([i, i + n, j], 1), np.stack([j, i + n, j + n], 1)])


def test_girth_of_cylinder():
    pos, idx = cylinder(0.3, 5)
    assert m.girth_diameter(pos, idx) == pytest.approx(0.6, rel=0.01)


def test_girth_ignores_a_thinner_neighbour():
    p1, i1 = cylinder(0.3, 5)
    p2, i2 = cylinder(0.05, 5, x=2)
    assert m.girth_diameter(np.concatenate([p1, p2]), np.concatenate([i1, i2 + len(p1)])) == pytest.approx(0.6, rel=0.01)


def test_girth_when_too_short():
    pos, idx = cylinder(0.1, 1.0)
    assert m.girth_diameter(pos, idx) == 0


def test_crown_of_a_disc():
    rng = np.random.default_rng(0)
    r, a = 4 * np.sqrt(rng.random(200000)), rng.random(200000) * 2 * np.pi
    assert m.crown(np.stack([r * np.cos(a), a * 0, r * np.sin(a)], 1)) == pytest.approx(8, rel=0.02)


def test_crown_base():
    y = np.linspace(3, 10, 5001)
    o = np.stack([y * 0, y, y * 0], 1)
    assert m.crown_base(o, np.tile([1.0, 0, 0], (5001, 1)), np.ones((5001, 1))) == pytest.approx(3.14, abs=0.01)
