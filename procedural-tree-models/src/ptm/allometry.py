"""Height and crown-width equations used to simulate the survey.

Coefficients are transcribed from the USDA Forest Service Forest Vegetation Simulator source
(public domain), github.com/USDAForestService/ForestVegetationSimulator:

* height-DBH (Curtis-Arney), Northeast variant: ``ne/htdbh.f``
* open-grown crown width: ``ls/cwcalc.f`` (Ek 1974; Bechtold 2003)

The plan called for the Urban Tree Database (RDS-2016-0005), but its download host was not
reachable from the build machine. These are forest-tree equations, so ``SETTING_HEIGHT`` shortens
street and park trees; those multipliers are judgment, not data.
"""
import math

CM_PER_IN, M_PER_FT = 2.54, 0.3048
HOPKINS = -13.5  # Bechtold's Hopkins index, roughly, for New Haven (coastal, 41.3 N)

# P2, P3, P4, bud diameter (in)
HEIGHT = {
    "ACPL": (209.8555358, 2.95281334, -0.36787496, 0.2),  # sugar maple used for Norway maple
    "QUPA": (196.0564703, 3.0067167, -0.38499624, 0.2),   # FVS maps pin oak to scarlet oak
    "GLTR": (109.7324294, 2.25025802, -0.41297463, 0.1),  # misc. hardwoods used for honeylocust
    "ACRU": (268.5564351, 3.11432843, -0.29411156, 0.2),
    "QURU": (700.0636452, 4.10607389, -0.21392785, 0.2),
    "PIST": (2108.844224, 5.65948135, -0.18563136, 0.4),
}


def _ek(a, b, c, cap):
    return lambda d: min(a + b * d**c, cap)


CROWN = {
    "ACPL": _ek(0.868, 4.150, 0.7514, 54),
    "ACRU": _ek(0.0, 4.776, 0.7656, 55),
    "QURU": _ek(2.850, 3.782, 0.7968, 82),
    "PIST": _ek(1.620, 3.197, 0.7981, 58),
    "QUPA": lambda d: min(-5.6268 + 1.7808 * d + 0.1231 * 90 + 0.1578 * HOPKINS, 63),
    "GLTR": lambda d: min(4.1971 + 1.5567 * d + 0.0880 * 90, 46),
}

SETTING_HEIGHT = {"street": 0.75, "park": 0.85, "forest": 1.0}
SETTING_CROWN = {"street": 0.92, "park": 1.0, "forest": 0.68}


def height_m(code, dbh_cm):
    p2, p3, p4, bud = HEIGHT[code]
    d = dbh_cm / CM_PER_IN
    curve = lambda x: 4.5 + p2 * math.exp(-p3 * x**p4)
    h = curve(d) if d >= 3 else (curve(3) - 4.51) * (d - bud) / (3 - bud) + 4.51
    return h * M_PER_FT


def crown_m(code, dbh_cm):
    """Open-grown crown diameter. Below 5 in, where the linear fits do not reach zero, scale down."""
    d = dbh_cm / CM_PER_IN
    if d >= 5:
        return CROWN[code](d) * M_PER_FT
    return CROWN[code](5) * M_PER_FT * (0.25 + 0.75 * d / 5)
