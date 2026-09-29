"""Small, well-tested numerical helpers shared by the engine."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np
from scipy.optimize import brentq

from apb.core.errors import ConvergenceError


def isotonic_increasing(y: Sequence[float], w: Sequence[float] | None = None) -> list[float]:
    """Weighted isotonic (non-decreasing) regression by Pool-Adjacent-Violators.

    Returns the least-squares non-decreasing sequence closest to ``y``. Used to
    reconcile distillation data that violate monotonicity (measurement noise)
    with the smallest possible total adjustment.
    """
    n = len(y)
    weights = [1.0] * n if w is None else [float(x) for x in w]
    blocks: list[list[float]] = []  # [value, weight, count]
    for yi, wi in zip(y, weights, strict=True):
        blocks.append([float(yi), wi, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            v2, w2, c2 = blocks.pop()
            v1, w1, c1 = blocks.pop()
            wt = w1 + w2
            blocks.append([(v1 * w1 + v2 * w2) / wt, wt, c1 + c2])
    out: list[float] = []
    for v, _, c in blocks:
        out.extend([v] * int(c))
    return out


def solve_monotone(f: Callable[[float], float], target: float, lo: float, hi: float, *,
                   xtol: float = 1e-10) -> float:
    """Solve f(x) = target for monotone f on [lo, hi] with Brent's method."""
    flo, fhi = f(lo) - target, f(hi) - target
    if flo == 0:
        return lo
    if fhi == 0:
        return hi
    if flo * fhi > 0:
        raise ConvergenceError(f"target {target:g} not bracketed in [{lo:g}, {hi:g}]")
    return float(brentq(lambda x: f(x) - target, lo, hi, xtol=xtol, maxiter=200))


def numerical_gradient(f: Callable[[np.ndarray], float], x: np.ndarray, rel_step: float = 1e-6) -> np.ndarray:
    """Central-difference gradient with relative step (absolute floor 1e-8)."""
    x = np.asarray(x, dtype=float)
    g = np.zeros_like(x)
    for i in range(x.size):
        h = max(abs(x[i]) * rel_step, 1e-8)
        xp, xm = x.copy(), x.copy()
        xp[i] += h
        xm[i] -= h
        g[i] = (f(xp) - f(xm)) / (2 * h)
    return g


def fsum_weighted(values: Sequence[float], weights: Sequence[float]) -> float:
    return math.fsum(v * w for v, w in zip(values, weights, strict=True))
