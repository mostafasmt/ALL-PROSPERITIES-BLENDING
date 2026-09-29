"""Activity-coefficient models (user-supplied binary parameters).

* NRTL (Renon & Prausnitz, 1968):
    ln γ_i = Σ_j τ_ji G_ji x_j / Σ_k G_ki x_k
             + Σ_j [x_j G_ij / Σ_k G_kj x_k] (τ_ij - Σ_m x_m τ_mj G_mj / Σ_k G_kj x_k),
    G_ij = exp(-α_ij τ_ij),  τ_ii = 0.
* Wilson (1964):
    ln γ_i = 1 - ln(Σ_j x_j Λ_ij) - Σ_k x_k Λ_ki / Σ_j x_j Λ_kj,  Λ_ii = 1.

Both satisfy the Gibbs-Duhem equation (verified numerically in the test suite).
Modified Raoult's law:  y_i P = x_i γ_i P_i^sat.
UNIFAC (group contribution) is planned; parameters must then come from the
published group tables.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from apb.core.errors import ValidationError


def _x(x: Sequence[float]) -> np.ndarray:
    xa = np.asarray(x, dtype=float)
    if np.any(xa < 0) or xa.sum() <= 0:
        raise ValidationError("mole fractions must be non-negative and not all zero")
    return xa / xa.sum()


def nrtl_ln_gamma(x: Sequence[float], tau: Sequence[Sequence[float]], alpha: Sequence[Sequence[float]]) -> np.ndarray:
    xa = _x(x)
    t = np.asarray(tau, dtype=float)
    a = np.asarray(alpha, dtype=float)
    n = xa.size
    if t.shape != (n, n) or a.shape != (n, n):
        raise ValidationError("tau and alpha must be n x n")
    g = np.exp(-a * t)
    den = g.T @ xa  # den[i] = Σ_k G_ki x_k
    num = (t * g).T @ xa  # num[i] = Σ_j τ_ji G_ji x_j
    ln_g = num / den
    for i in range(n):
        s = 0.0
        for j in range(n):
            s += xa[j] * g[i, j] / den[j] * (t[i, j] - num[j] / den[j])
        ln_g[i] += s
    return ln_g


def wilson_ln_gamma(x: Sequence[float], lam: Sequence[Sequence[float]]) -> np.ndarray:
    xa = _x(x)
    L = np.asarray(lam, dtype=float)
    n = xa.size
    if L.shape != (n, n) or np.any(L <= 0):
        raise ValidationError("Wilson Λ must be an n x n matrix of positive numbers")
    s = L @ xa  # s[i] = Σ_j x_j Λ_ij
    return 1.0 - np.log(s) - (L.T @ (xa / s))


def modified_raoult_bubble_p(x: Sequence[float], gamma: Sequence[float], psat: Sequence[float]
                             ) -> tuple[float, np.ndarray]:
    xa = _x(x)
    pi = xa * np.asarray(gamma, dtype=float) * np.asarray(psat, dtype=float)
    p = float(pi.sum())
    return p, pi / p


def excess_gibbs_rt(x: Sequence[float], ln_gamma: np.ndarray) -> float:
    """g^E/RT = Σ x_i ln γ_i."""
    return float(_x(x) @ ln_gamma)
