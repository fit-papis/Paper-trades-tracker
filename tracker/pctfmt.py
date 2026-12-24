"""Percent text that never claims a milestone it didn't reach. 24.5 to 24.99 shows as 24.9, not 25 (and the same
under 30, 50, 55, 80, 100, and under a 15% loss for the stop). Everything else rounds normally."""

from __future__ import annotations

import math
from typing import Optional

MARKS = (15, 25, 30, 50, 55, 80, 100)


def _half_up(a: float, digits: int) -> float:
    k = 10 ** digits
    return math.floor(a * k + 0.5) / k


def honest(v: float, digits: int = 0) -> float:
    """The number to show: rounded half up to `digits`, except that a value which would round up onto a mark it
    hasn't reached is cut to one decimal below it (24.96 -> 24.9)."""
    a = abs(v)
    r = _half_up(a, digits)
    if any(a < m <= r for m in MARKS):
        r = math.floor(a * 10) / 10
    return math.copysign(r, v) if r else 0.0


def label(v: Optional[float], digits: int = 0, signed: bool = True) -> str:
    if v is None:
        return "–"
    x = honest(v, digits)
    places = digits if x == round(x, digits) else 1
    sign = "+" if signed and x > 0 else ""
    return "%s%.*f%%" % (sign, places, x)
