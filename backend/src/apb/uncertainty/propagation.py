"""Uncertainty propagation.

* **Linear (first-order, GUM)**: u_y² = Σ (∂y/∂x_i · u_i)² + u_method²,
  sensitivities by central differences. Inputs are assumed uncorrelated.
* **Monte Carlo (GUM Supplement 1)**: inputs sampled from normal distributions
  truncated to physical limits; the method uncertainty is added as an
  independent normal error on the output. Reproducible via ``seed``.

Unknown input uncertainties are NOT silently treated as zero: callers receive
the list of inputs without uncertainty so results can state that the reported
uncertainty is a lower bound.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from apb.core.numerics import numerical_gradient


@dataclass(frozen=True)
class PropagationResult:
    std: float
    sensitivities: tuple[float, ...]
    contributions: tuple[float, ...]  # (∂y/∂x_i · u_i)²
    method_std: float
    low: float | None = None  # MC percentile interval (2.5 %)
    high: float | None = None  # (97.5 %)
    mean: float | None = None
    samples: int = 0
    method: str = "linear"


def linear(f: Callable[[np.ndarray], float], x: Sequence[float], u: Sequence[float],
           method_std: float = 0.0) -> PropagationResult:
    xa = np.asarray(x, dtype=float)
    ua = np.asarray(u, dtype=float)
    g = numerical_gradient(f, xa)
    contrib = (g * ua) ** 2
    std = math.sqrt(float(contrib.sum()) + method_std**2)
    return PropagationResult(std, tuple(float(v) for v in g), tuple(float(c) for c in contrib), method_std)


def monte_carlo(f: Callable[[np.ndarray], float], x: Sequence[float], u: Sequence[float], *,
                method_std: float = 0.0, n: int = 2000, seed: int = 12345,
                lower: Sequence[float | None] | None = None, upper: Sequence[float | None] | None = None,
                ) -> PropagationResult:
    rng = np.random.default_rng(seed)
    xa = np.asarray(x, dtype=float)
    ua = np.asarray(u, dtype=float)
    k = xa.size
    samples = rng.normal(xa, ua, size=(n, k))
    lo = np.array([-np.inf if (lower is None or lower[i] is None) else lower[i] for i in range(k)], dtype=float)
    hi = np.array([np.inf if (upper is None or upper[i] is None) else upper[i] for i in range(k)], dtype=float)
    samples = np.clip(samples, lo, hi)
    ys = []
    for row in samples:
        try:
            ys.append(f(row))
        except Exception:  # sample outside a rule's domain: resample-free rejection
            continue
    y = np.array(ys, dtype=float)
    y = y[np.isfinite(y)]
    if method_std > 0 and y.size:
        y = y + rng.normal(0.0, method_std, size=y.size)
    if y.size < max(10, n // 2):
        return PropagationResult(float("nan"), (), (), method_std, samples=int(y.size), method="monte_carlo")
    lin = linear(f, x, u, 0.0)
    return PropagationResult(float(np.std(y, ddof=1)), lin.sensitivities, lin.contributions, method_std,
                             float(np.percentile(y, 2.5)), float(np.percentile(y, 97.5)), float(np.mean(y)),
                             int(y.size), "monte_carlo")


def rss(*values: float) -> float:
    """Root-sum-square combination of independent standard uncertainties."""
    return math.sqrt(math.fsum(v * v for v in values))
