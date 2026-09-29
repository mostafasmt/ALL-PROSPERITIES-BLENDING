"""Cubic equations of state: Peng-Robinson (1976/1978) and Soave-Redlich-Kwong (1972).

Generic two-parameter cubic form

    P = RT/(v - b) - a(T) / ((v + ε b)(v + σ b))

PR:  ε = 1-√2, σ = 1+√2, Ωa = 0.45724, Ωb = 0.07780,
     κ = 0.37464 + 1.54226ω - 0.26992ω²            (ω <= 0.491)
     κ = 0.379642 + 1.48503ω - 0.164423ω² + 0.016666ω³   (PR78, ω > 0.491)
SRK: ε = 0, σ = 1, Ωa = 0.42748, Ωb = 0.08664, m = 0.480 + 1.574ω - 0.176ω²
α(T) = [1 + κ(1 - √Tr)]²;  van der Waals one-fluid mixing with binary k_ij.

Known limitations (documented, not hidden): cubic EOS liquid densities are
typically 5-15 % in error without volume translation; polar/associating
systems (water, alcohols, amines) need CPA or activity models (roadmap).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from apb.core.errors import ConvergenceError, ValidationError
from apb.thermo.components import Component

R = 8.314462618
SQRT2 = math.sqrt(2.0)


@dataclass(frozen=True)
class EOSParams:
    name: str
    eps: float
    sigma: float
    omega_a: float
    omega_b: float


PR = EOSParams("Peng-Robinson", 1.0 - SQRT2, 1.0 + SQRT2, 0.45724, 0.07780)
SRK = EOSParams("Soave-Redlich-Kwong", 0.0, 1.0, 0.42748, 0.08664)


def _kappa(model: EOSParams, omega: float) -> float:
    if model is SRK:
        return 0.480 + 1.574 * omega - 0.176 * omega**2
    if omega <= 0.491:
        return 0.37464 + 1.54226 * omega - 0.26992 * omega**2
    return 0.379642 + 1.48503 * omega - 0.164423 * omega**2 + 0.016666 * omega**3


class CubicEOS:
    """Cubic EOS for a mixture of components with known Tc, Pc, ω."""

    def __init__(self, components: Sequence[Component], model: str = "PR",
                 kij: np.ndarray | Sequence[Sequence[float]] | None = None) -> None:
        if model.upper() in ("PR", "PENG-ROBINSON"):
            self.p = PR
        elif model.upper() in ("SRK", "SOAVE-REDLICH-KWONG"):
            self.p = SRK
        else:
            raise ValidationError(f"unknown EOS model '{model}' (use PR or SRK)")
        missing = [c.name for c in components if not c.has_critical]
        if missing:
            raise ValidationError(f"critical constants missing for {', '.join(missing)}", code="EOS.MISSING_DATA")
        self.components = list(components)
        self.n = len(self.components)
        self.tc = np.array([c.tc for c in self.components], dtype=float)
        self.pc = np.array([c.pc for c in self.components], dtype=float)
        self.omega = np.array([c.omega for c in self.components], dtype=float)
        self.kappa = np.array([_kappa(self.p, w) for w in self.omega])
        self.ac = self.p.omega_a * R**2 * self.tc**2 / self.pc
        self.b_i = self.p.omega_b * R * self.tc / self.pc
        self.kij = np.zeros((self.n, self.n)) if kij is None else np.array(kij, dtype=float)
        if self.kij.shape != (self.n, self.n):
            raise ValidationError("kij must be an n x n matrix")

    # ------------------------------------------------------------------ parameters
    def a_i(self, t: float) -> np.ndarray:
        alpha = (1.0 + self.kappa * (1.0 - np.sqrt(t / self.tc))) ** 2
        return self.ac * alpha

    def mixture(self, t: float, x: np.ndarray) -> tuple[float, float, np.ndarray]:
        ai = self.a_i(t)
        aij = np.sqrt(np.outer(ai, ai)) * (1.0 - self.kij)
        a = float(x @ aij @ x)
        b = float(x @ self.b_i)
        return a, b, aij

    # ------------------------------------------------------------------ Z roots
    def z_roots(self, t: float, p: float, x: Sequence[float]) -> list[float]:
        xa = _norm(x)
        a, b, _ = self.mixture(t, xa)
        A, B = a * p / (R * t) ** 2, b * p / (R * t)
        e, s = self.p.eps, self.p.sigma
        coeffs = [1.0, (e + s) * B - B - 1.0, e * s * B**2 - (e + s) * B * (B + 1.0) + A,
                  -(e * s * B**2 * (B + 1.0) + A * B)]
        roots = np.roots(coeffs)
        real = sorted(float(r.real) for r in roots if abs(r.imag) < 1e-10 * max(1.0, abs(r.real)) and r.real > B)
        if not real:  # pragma: no cover - a cubic with physical coefficients always has one root > B
            raise ConvergenceError("no physical compressibility-factor root")
        return real

    def ln_phi(self, t: float, p: float, x: Sequence[float], z: float) -> np.ndarray:
        xa = _norm(x)
        a, b, aij = self.mixture(t, xa)
        A, B = a * p / (R * t) ** 2, b * p / (R * t)
        e, s = self.p.eps, self.p.sigma
        bi_b = self.b_i / b
        term = (2.0 * (aij @ xa) / a - bi_b)
        log_arg = math.log((z + s * B) / (z + e * B))
        return bi_b * (z - 1.0) - math.log(z - B) - A / (B * (s - e)) * term * log_arg

    def z(self, t: float, p: float, x: Sequence[float], phase: str = "stable") -> float:
        roots = self.z_roots(t, p, x)
        if phase == "liquid":
            return roots[0]
        if phase == "vapor":
            return roots[-1]
        if phase != "stable":
            raise ValidationError("phase must be 'liquid', 'vapor' or 'stable'")
        if len(roots) == 1:
            return roots[0]
        xa = _norm(x)
        g = [float(xa @ self.ln_phi(t, p, xa, zz)) for zz in (roots[0], roots[-1])]
        return roots[0] if g[0] <= g[1] else roots[-1]

    def phi(self, t: float, p: float, x: Sequence[float], phase: str = "stable") -> np.ndarray:
        z = self.z(t, p, x, phase)
        return np.exp(self.ln_phi(t, p, x, z))

    def molar_volume(self, t: float, p: float, x: Sequence[float], phase: str = "stable") -> float:
        """Molar volume [m3/mol] (no volume translation)."""
        return self.z(t, p, x, phase) * R * t / p

    def density(self, t: float, p: float, x: Sequence[float], phase: str = "stable") -> float:
        """Mass density [kg/m3] (no volume translation - liquid values are approximate)."""
        xa = _norm(x)
        mw = float(xa @ np.array([c.mw for c in self.components])) / 1000.0
        return mw / self.molar_volume(t, p, xa, phase)

    def enthalpy_departure(self, t: float, p: float, x: Sequence[float], phase: str = "stable") -> float:
        """Residual enthalpy H - H^ig [J/mol]."""
        xa = _norm(x)
        z = self.z(t, p, xa, phase)
        a, b, _ = self.mixture(t, xa)
        h = 1e-4 * t
        dadt = (self.mixture(t + h, xa)[0] - self.mixture(t - h, xa)[0]) / (2 * h)
        B = b * p / (R * t)
        e, s = self.p.eps, self.p.sigma
        return R * t * (z - 1.0) + (t * dadt - a) / (b * (s - e)) * math.log((z + s * B) / (z + e * B))

    # ------------------------------------------------------------------ pure-component saturation
    def psat(self, t: float, i: int = 0, *, tol: float = 1e-10, max_iter: int = 300) -> float:
        """Saturation pressure [Pa] of component ``i`` at ``t`` (fugacity equality)."""
        tc, pc, w = self.tc[i], self.pc[i], self.omega[i]
        if t >= tc:
            raise ValidationError(f"T = {t:g} K is not below Tc = {tc:g} K")
        x = np.zeros(self.n)
        x[i] = 1.0
        p = pc * math.exp(5.373 * (1.0 + w) * (1.0 - tc / t))
        for _ in range(max_iter):
            roots = self.z_roots(t, p, x)
            if len(roots) < 3:
                # outside the three-root region: nudge towards it
                zl_guess = roots[0]
                p *= 0.9 if zl_guess > 0.3 else 1.1
                continue
            zl, zv = roots[0], roots[-1]
            ln_fl = self.ln_phi(t, p, x, zl)[i]
            ln_fv = self.ln_phi(t, p, x, zv)[i]
            ratio = math.exp(ln_fl - ln_fv)
            p_new = p * ratio
            if abs(ratio - 1.0) < tol:
                return p_new
            p = p_new
        raise ConvergenceError(f"saturation pressure did not converge at T = {t:g} K")


def wilson_k(components: Sequence[Component], t: float, p: float) -> np.ndarray:
    """Wilson (1968) K-value estimate: K = (Pc/P) exp(5.373 (1+ω)(1 - Tc/T))."""
    return np.array([(c.pc / p) * math.exp(5.373 * (1.0 + c.omega) * (1.0 - c.tc / t))  # type: ignore[operator]
                     for c in components])


def _norm(x: Sequence[float]) -> np.ndarray:
    xa = np.asarray(x, dtype=float)
    if xa.ndim != 1 or np.any(xa < 0) or not np.all(np.isfinite(xa)):
        raise ValidationError("composition must be a finite, non-negative vector")
    s = xa.sum()
    if s <= 0:
        raise ValidationError("composition sums to zero")
    return xa / s
