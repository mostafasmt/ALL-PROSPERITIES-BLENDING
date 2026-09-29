"""Vapour-liquid equilibrium: Rachford-Rice, stability analysis, PT flash, bubble/dew points.

* Rachford-Rice solved by Brent's method inside the asymptote bracket
  (Whitson & Michelsen, 1989), allowing negative flash.
* Michelsen (1982) tangent-plane stability test with Wilson-initialised
  vapour-like and liquid-like trial phases.
* Successive substitution on K_i = φ_i^L / φ_i^V.

Two-phase (VLE) only; liquid-liquid and three-phase flash are on the roadmap.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.optimize import brentq

from apb.core.errors import ConvergenceError, Issue, ValidationError, info, warning
from apb.thermo.eos import CubicEOS, wilson_k


def rachford_rice(z: np.ndarray, k: np.ndarray) -> float:
    """Vapour fraction β solving Σ z_i (K_i - 1)/(1 + β(K_i - 1)) = 0 (may lie outside [0, 1])."""
    z = np.asarray(z, dtype=float)
    k = np.asarray(k, dtype=float)
    if np.all(k > 1.0):
        return 1.0 + 1e3  # all-vapour region
    if np.all(k < 1.0):
        return -1e3
    kmax, kmin = float(k.max()), float(k.min())
    lo = 1.0 / (1.0 - kmax)
    hi = 1.0 / (1.0 - kmin)
    span = hi - lo
    lo, hi = lo + 1e-12 * span, hi - 1e-12 * span

    def f(beta: float) -> float:
        return float(np.sum(z * (k - 1.0) / (1.0 + beta * (k - 1.0))))

    return float(brentq(f, lo, hi, xtol=1e-14, maxiter=500))


@dataclass
class FlashResult:
    temperature: float
    pressure: float
    phase: str  # "two-phase" | "liquid" | "vapor"
    beta: float  # vapour mole fraction
    x: list[float]
    y: list[float]
    k: list[float]
    z_liquid: float | None
    z_vapor: float | None
    iterations: int
    converged: bool
    issues: list[Issue] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["issues"] = [i.to_dict() for i in self.issues]
        return d


def stability_test(eos: CubicEOS, z: np.ndarray, t: float, p: float, *, tol: float = 1e-10,
                   max_iter: int = 500) -> tuple[bool, np.ndarray | None]:
    """Michelsen tangent-plane test. Returns (stable, K = y/x estimate if unstable)."""
    zf = eos.z(t, p, z, "stable")
    d = np.log(np.maximum(z, 1e-300)) + eos.ln_phi(t, p, z, zf)
    kw = wilson_k(eos.components, t, p)
    for kind, trial in (("vapor", z * kw), ("liquid", z / kw)):
        w = trial.copy()
        for _ in range(max_iter):
            ww = w / w.sum()
            w_new = np.exp(d - eos.ln_phi(t, p, ww, eos.z(t, p, ww, "stable")))
            done = float(np.max(np.abs(np.log(w_new) - np.log(np.maximum(w, 1e-300))))) < tol
            w = w_new
            if done:
                break
        s = float(w.sum())
        ww = w / s
        if s > 1.0 + 1e-8 and not np.allclose(ww, z, atol=1e-6):
            present = z > 0  # absent components keep their Wilson estimate
            k = kw.copy()
            if kind == "vapor":
                k[present] = ww[present] / z[present]
            else:
                k[present] = z[present] / np.maximum(ww[present], 1e-300)
            return False, k
    return True, None


def _phase_label(eos: CubicEOS, z: np.ndarray, t: float, p: float) -> tuple[str, float]:
    roots = eos.z_roots(t, p, z)
    zr = eos.z(t, p, z, "stable")
    if len(roots) > 1:
        return ("vapor" if zr == roots[-1] else "liquid"), zr
    _, b, _ = eos.mixture(t, z)
    v = zr * 8.314462618 * t / p
    return ("vapor" if v / b > 1.75 else "liquid"), zr


def pt_flash(eos: CubicEOS, z: list[float] | np.ndarray, t: float, p: float, *, tol: float = 1e-10,
             max_iter: int = 1000) -> FlashResult:
    """Isothermal-isobaric two-phase flash."""
    if t <= 0 or p <= 0:
        raise ValidationError("temperature and pressure must be positive")
    zf = np.asarray(z, dtype=float)
    if zf.size != eos.n or np.any(zf < 0) or zf.sum() <= 0:
        raise ValidationError("feed composition must be non-negative with one entry per component")
    zf = zf / zf.sum()
    issues: list[Issue] = []
    if eos.n == 1:
        if t >= eos.tc[0]:
            phase = "vapor"
            issues.append(info("FLASH.SUPERCRITICAL", "pure component above its critical temperature"))
        else:
            phase = "liquid" if p > eos.psat(t) else "vapor"
        zr = eos.z(t, p, zf, phase)
        return FlashResult(t, p, phase, 1.0 if phase == "vapor" else 0.0, zf.tolist(), zf.tolist(), [1.0],
                           zr if phase == "liquid" else None, zr if phase == "vapor" else None, 0, True, issues)
    stable, k_guess = stability_test(eos, zf, t, p)
    if stable:
        phase, zr = _phase_label(eos, zf, t, p)
        issues.append(info("FLASH.STABLE", f"feed is a stable single {phase}-like phase (tangent-plane test)"))
        return FlashResult(t, p, phase, 1.0 if phase == "vapor" else 0.0, zf.tolist(), zf.tolist(),
                           [1.0] * eos.n, None if phase == "vapor" else zr, zr if phase == "vapor" else None, 0,
                           True, issues)
    k = k_guess if k_guess is not None else wilson_k(eos.components, t, p)
    for it in range(1, max_iter + 1):
        beta = rachford_rice(zf, k)
        b = min(max(beta, 0.0), 1.0)
        x = zf / (1.0 + b * (k - 1.0))
        y = k * x
        x, y = x / x.sum(), y / y.sum()
        zl, zv = eos.z(t, p, x, "liquid"), eos.z(t, p, y, "vapor")
        k_new = np.exp(eos.ln_phi(t, p, x, zl) - eos.ln_phi(t, p, y, zv))
        err = float(np.max(np.abs(np.log(k_new) - np.log(k))))
        k = k_new
        if err < tol:
            beta = rachford_rice(zf, k)
            if beta <= 0.0 or beta >= 1.0 or np.allclose(k, 1.0, atol=1e-6):
                phase = "vapor" if beta >= 1.0 else "liquid"
                issues.append(warning("FLASH.SINGLE_PHASE_AFTER_SS", f"converged to single {phase} phase"))
                return FlashResult(t, p, phase, float(min(max(beta, 0.0), 1.0)), zf.tolist(), zf.tolist(),
                                   k.tolist(), zl, zv, it, True, issues)
            x = zf / (1.0 + beta * (k - 1.0))
            y = k * x
            return FlashResult(t, p, "two-phase", float(beta), (x / x.sum()).tolist(), (y / y.sum()).tolist(),
                               k.tolist(), zl, zv, it, True, issues)
    raise ConvergenceError(f"PT flash did not converge in {max_iter} iterations (near-critical?)")


def bubble_pressure(eos: CubicEOS, x: list[float] | np.ndarray, t: float, *, p_guess: float | None = None,
                    tol: float = 1e-9, max_iter: int = 500) -> tuple[float, np.ndarray]:
    xa = np.asarray(x, dtype=float) / np.sum(x)
    kw = wilson_k(eos.components, t, 101325.0)
    p = p_guess or float(np.sum(xa * kw) * 101325.0)
    k = wilson_k(eos.components, t, p)
    for _ in range(max_iter):
        y = k * xa
        s = float(y.sum())
        y = y / s
        zl, zv = eos.z(t, p, xa, "liquid"), eos.z(t, p, y, "vapor")
        k = np.exp(eos.ln_phi(t, p, xa, zl) - eos.ln_phi(t, p, y, zv))
        s = float(np.sum(k * xa))
        p_new = p * s
        if abs(s - 1.0) < tol:
            return p_new, (k * xa) / s
        p = p_new
    raise ConvergenceError("bubble-point pressure did not converge")


def dew_pressure(eos: CubicEOS, y: list[float] | np.ndarray, t: float, *, p_guess: float | None = None,
                 tol: float = 1e-9, max_iter: int = 500) -> tuple[float, np.ndarray]:
    ya = np.asarray(y, dtype=float) / np.sum(y)
    kw = wilson_k(eos.components, t, 101325.0)
    p = p_guess or float(101325.0 / np.sum(ya / kw))
    k = wilson_k(eos.components, t, p)
    for _ in range(max_iter):
        x = ya / k
        x = x / x.sum()
        zl, zv = eos.z(t, p, x, "liquid"), eos.z(t, p, ya, "vapor")
        k = np.exp(eos.ln_phi(t, p, x, zl) - eos.ln_phi(t, p, ya, zv))
        s = float(np.sum(ya / k))
        p_new = p / s
        if abs(s - 1.0) < tol:
            return p_new, (ya / k) / s
        p = p_new
    raise ConvergenceError("dew-point pressure did not converge")


def is_close_to_critical(eos: CubicEOS, t: float) -> bool:
    return bool(np.any(np.abs(t / eos.tc - 1.0) < 0.02))


__all__ = ["FlashResult", "bubble_pressure", "dew_pressure", "pt_flash", "rachford_rice", "stability_test"]
