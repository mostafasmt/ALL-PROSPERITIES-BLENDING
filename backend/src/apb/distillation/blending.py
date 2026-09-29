"""Blending of distillation curves.

Method
------
Each component curve is converted to a TBP (true boiling point) curve, which
represents a true component distribution and is therefore additive:

    X_blend(T) = Σ f_i · X_i(T)

where X_i(T) is the cumulative fraction distilled at T and f_i the fraction of
component i on the curve basis (volume for vol% curves, mass for wt% curves).
The blended TBP is obtained by inverting X_blend(T) at the reporting percents.
ASTM D86 curves are NOT additive (D86 is a non-equilibrium, low-reflux batch
distillation); they are blended in TBP space and converted back.

Tails outside each component's measured range come from the Riazi
distribution model and are flagged in the returned issues.
"""

from __future__ import annotations

import numpy as np

from apb.core.errors import InsufficientDataError, Issue, info, warning
from apb.core.numerics import solve_monotone
from apb.core.provenance import DataQuality, Source, weakest_quality
from apb.distillation.conversions import tbp_to_d86, to_tbp
from apb.distillation.curves import CurveBasis, CurveType, DistillationCurve

REPORT_PERCENTS = (0.0, 1.0, 2.0, 5.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 95.0, 98.0, 99.0, 100.0)


def blend_tbp_curves(curves: list[DistillationCurve], fractions: list[float] | np.ndarray,
                     basis: CurveBasis, percents: tuple[float, ...] = REPORT_PERCENTS
                     ) -> tuple[DistillationCurve, list[Issue]]:
    """Blend TBP curves that share ``basis`` using fractions on that same basis."""
    if len(curves) != len(fractions) or not curves:
        raise InsufficientDataError("one curve per component is required")
    issues: list[Issue] = []
    f = np.asarray(fractions, dtype=float)
    f = f / f.sum()
    for c in curves:
        if not c.curve_type.is_true_boiling:
            raise InsufficientDataError("blend_tbp_curves expects TBP curves")
        if c.basis != basis:
            raise InsufficientDataError("all curves must share the requested basis")
    t_lo = min(c.temperature_at(0.0) for c in curves)
    t_hi = max(c.temperature_at(100.0) for c in curves)

    def x_blend(t: float) -> float:
        return float(sum(fi * c.percent_at(t) for fi, c in zip(f, curves, strict=True)))

    temps: list[float] = []
    for p in percents:
        if p <= 0.0:
            temps.append(t_lo)
        elif p >= 100.0:
            temps.append(t_hi)
        else:
            temps.append(solve_monotone(x_blend, p, t_lo, t_hi, xtol=1e-6))
    # enforce strict monotonicity (flat regions of X(T) can produce ties at machine precision)
    for i in range(1, len(temps)):
        if temps[i] <= temps[i - 1]:
            temps[i] = temps[i - 1] + 1e-6
    # The blend is data-backed only where every contributing component is inside its own data range:
    # T in [max_i T_i(lo_i), min_i T_i(hi_i)]  ->  percents [X_blend(T_a), X_blend(T_b)].
    used = [c for fi, c in zip(f, curves, strict=True) if fi > 0]
    t_a = max(c.temperature_at(c.data_range[0]) for c in used)
    t_b = min(c.temperature_at(c.data_range[1]) for c in used)
    p_a = 0.0 if all(c.data_range[0] <= 0.0 for c in used) else x_blend(t_a)
    p_b = 100.0 if all(c.data_range[1] >= 100.0 for c in used) else x_blend(t_b)
    supported = None if (p_a <= 0.0 and p_b >= 100.0) else (round(p_a, 6), round(max(p_a, p_b), 6))
    extrapolated = [c.label or f"component {i + 1}" for i, c in enumerate(curves)
                    if c.data_range[0] > 0 or c.data_range[1] < 100]
    if extrapolated:
        rng = ("" if supported is None
               else f"; the blend is data-backed between {supported[0]:.1f} and {supported[1]:.1f} %")
        issues.append(info("DISTILLATION.TAILS_EXTRAPOLATED",
                           "curve tails outside measured ranges were extrapolated (Riazi distribution) for: "
                           + ", ".join(extrapolated) + rng))
    q = weakest_quality([c.quality for c in curves] + [DataQuality.CALCULATED])
    out = DistillationCurve(CurveType.TBP, basis, tuple(percents), tuple(temps), None, q,
                            Source("calculation", method="TBP blending: X(T) = Σ f_i X_i(T)"), "blend",
                            ("blended in TBP space (additive true-boiling distributions)",), supported)
    return out, issues


def blend_curves(curves: list[DistillationCurve], vol_fractions: np.ndarray | None,
                 mass_fractions: np.ndarray | None, *, d86_method: str = "daubert_1994",
                 d86_max_tbp95: float | None = None
                 ) -> tuple[DistillationCurve | None, DistillationCurve | None, list[Issue]]:
    """Blend arbitrary supported curves. Returns (TBP, D86 or None, issues).

    D86 is only derived for volume-basis blends whose TBP 95 % point is at most ``d86_max_tbp95`` (K), because
    ASTM D86 does not apply to materials boiling much above ~400 °C.
    """
    issues: list[Issue] = []
    tbps: list[DistillationCurve] = []
    for c in curves:
        t, iss = to_tbp(c, d86_method)
        issues.extend(iss)
        tbps.append(t)
    bases = {t.basis for t in tbps}
    if len(bases) > 1:
        issues.append(warning("DISTILLATION.MIXED_BASIS",
                              "components have curves on different bases (vol% and wt%); convert them to a "
                              "common basis (characterization) before blending"))
        return None, None, issues
    basis = bases.pop()
    frac = vol_fractions if basis == CurveBasis.VOLUME else mass_fractions
    if frac is None:
        issues.append(warning("DISTILLATION.NO_FRACTIONS",
                              f"{basis.value} fractions are unavailable, curves cannot be blended"))
        return None, None, issues
    tbp, iss = blend_tbp_curves(tbps, frac, basis)
    issues.extend(iss)
    d86 = None
    if basis == CurveBasis.VOLUME and (d86_max_tbp95 is None or tbp.temperature_at(95.0) <= d86_max_tbp95):
        d86, iss = tbp_to_d86(tbp, d86_method)
        issues.extend(iss)
    return tbp, d86, issues
