"""Inter-conversion of distillation curves.

Implemented methods
-------------------
* ASTM D86 <-> TBP, **Daubert (1994)** / API TDB Procedure 3A1.1 (default).
  TBP50 = 0.8718 D86_50^1.0258 (°F); ΔTBP_i = A_i ΔD86_i^B_i for the intervals
  100-90, 90-70, 70-50, 50-30, 30-10, 10-0 %. The inverse is exact.
* ASTM D86 <-> TBP, **Riazi-Daubert (1986)**: TBP = a D86^b (K) at 0, 10, 30,
  50, 70, 90, 95 %. The inverse is exact.
* ASTM D1160 at reduced pressure -> atmospheric-equivalent temperature (AET),
  **Maxwell-Bonnell (1957)** as given in ASTM D1160 / D2892 annexes (Watson
  K = 12 assumed; no K correction applied).
* ASTM D1160 (AET) -> TBP: taken as equivalent (flagged). The API TDB graphical
  correction below 50 % is not implemented in phase 1.
* ASTM D2887 / D7169 simulated distillation -> TBP (mass basis): taken as
  approximately equivalent, as is standard practice (flagged).

A converted curve is always labelled ``CORRELATED`` (or ``ESTIMATED``) and
carries a note describing the method.
"""

from __future__ import annotations

import math

from apb.core.errors import InsufficientDataError, Issue, ValidationError, info, warning
from apb.core.provenance import DataQuality, Source, weakest_quality
from apb.distillation.curves import CurveBasis, CurveType, DistillationCurve

# ----------------------------------------------------------------------------- Daubert 1994
_DAUBERT_INTERVALS = [  # (upper %, lower %, A, B)
    (100.0, 90.0, 0.11798, 1.6606),
    (90.0, 70.0, 3.0419, 0.75497),
    (70.0, 50.0, 2.5282, 0.82002),
    (50.0, 30.0, 3.0305, 0.80076),
    (30.0, 10.0, 4.9004, 0.71644),
    (10.0, 0.0, 7.4012, 0.60244),
]
_DAUBERT_T50 = (0.8718, 1.0258)

# ----------------------------------------------------------------------------- Riazi-Daubert 1986
_RD86 = {0.0: (0.9177, 1.0019), 10.0: (0.5564, 1.0900), 30.0: (0.7617, 1.0425), 50.0: (0.9013, 1.0176),
         70.0: (0.8821, 1.0226), 90.0: (0.9552, 1.0110), 95.0: (0.8177, 1.0355)}

METHODS = ("daubert_1994", "riazi_daubert_1986")


def _k_to_f(t: float) -> float:
    return t * 1.8 - 459.67


def _f_to_k(t: float) -> float:
    return (t + 459.67) / 1.8


def _points_available(curve: DistillationCurve, pcts: list[float]) -> dict[float, float]:
    """Temperatures at the required percents, only where measured data cover them (no extrapolation).

    IBP (0 %) and FBP (100 %) are used only when explicitly given.
    """
    out: dict[float, float] = {}
    for p in pcts:
        if p in (0.0, 100.0):
            if p in curve.percents:
                out[p] = curve.temperatures[curve.percents.index(p)]
        elif curve.p_min <= p <= curve.p_max:
            out[p] = curve.temperature_at(p)
    return out


def _new_curve(src: DistillationCurve, ctype: CurveType, pts: dict[float, float], note: str,
               basis: CurveBasis | None = None) -> DistillationCurve:
    ps = sorted(pts)
    q = weakest_quality([src.quality, DataQuality.CORRELATED])
    return DistillationCurve(ctype, basis or src.basis, tuple(ps), tuple(pts[p] for p in ps), None, q,
                             Source("calculation", method=note, detail=f"converted from {src.curve_type.value}"),
                             src.label, (*src.notes, note), src.supported_range)


def d86_to_tbp(curve: DistillationCurve, method: str = "daubert_1994") -> tuple[DistillationCurve, list[Issue]]:
    if curve.curve_type != CurveType.D86:
        raise ValidationError(f"expected a D86 curve, got {curve.curve_type.value}")
    issues: list[Issue] = []
    if method == "daubert_1994":
        d = {p: _k_to_f(t) for p, t in _points_available(curve, [0, 10, 30, 50, 70, 90, 100]).items()}
        if 50.0 not in d:
            raise InsufficientDataError("Daubert (1994) conversion requires the D86 50 % temperature",
                                        code="DISTILLATION.MISSING_T50")
        a50, b50 = _DAUBERT_T50
        tbp = {50.0: a50 * d[50.0] ** b50}
        for hi, lo, a, b in _DAUBERT_INTERVALS[:3][::-1]:  # upward from 50: 70, 90, 100 %
            if hi in d and lo in d and lo in tbp:
                tbp[hi] = tbp[lo] + a * max(d[hi] - d[lo], 0.0) ** b
        for hi, lo, a, b in _DAUBERT_INTERVALS[3:]:  # downward from 50: 30, 10, 0 %
            if hi in d and lo in d and hi in tbp:
                tbp[lo] = tbp[hi] - a * max(d[hi] - d[lo], 0.0) ** b
        missing = sorted({0, 10, 30, 70, 90, 100} - set(tbp))
        if missing:
            issues.append(info("DISTILLATION.PARTIAL_CONVERSION",
                               f"TBP not computed at {missing} % (D86 data not available there)"))
        note = "ASTM D86 -> TBP, Daubert (1994) / API TDB 3A1.1"
        return _new_curve(curve, CurveType.TBP, {p: _f_to_k(t) for p, t in tbp.items()}, note), issues
    if method == "riazi_daubert_1986":
        d = _points_available(curve, list(_RD86))
        if len(d) < 2:
            raise InsufficientDataError("Riazi-Daubert (1986) needs D86 points at 0/10/30/50/70/90/95 %")
        tbp = {p: _RD86[p][0] * t ** _RD86[p][1] for p, t in d.items()}
        note = "ASTM D86 -> TBP, Riazi & Daubert (1986)"
        return _new_curve(curve, CurveType.TBP, tbp, note), issues
    raise ValidationError(f"unknown D86->TBP method '{method}' (choose {METHODS})")


def tbp_to_d86(curve: DistillationCurve, method: str = "daubert_1994") -> tuple[DistillationCurve, list[Issue]]:
    """Inverse conversion (TBP must be on a volume basis)."""
    if not curve.curve_type.is_true_boiling:
        raise ValidationError(f"expected a TBP curve, got {curve.curve_type.value}")
    issues: list[Issue] = []
    if curve.basis != CurveBasis.VOLUME:
        issues.append(warning("DISTILLATION.BASIS", "TBP->D86 correlations are defined on a volume basis; "
                                                    "a mass-basis TBP was used as-is"))
    if method == "daubert_1994":
        t = {p: _k_to_f(curve.temperature_at(p)) for p in (0, 10, 30, 50, 70, 90, 100)}
        a50, b50 = _DAUBERT_T50
        d86 = {50.0: (t[50] / a50) ** (1.0 / b50)}
        for hi, lo, a, b in _DAUBERT_INTERVALS[:3][::-1]:
            d86[hi] = d86[lo] + (max(t[hi] - t[lo], 0.0) / a) ** (1.0 / b)
        for hi, lo, a, b in _DAUBERT_INTERVALS[3:]:
            d86[lo] = d86[hi] - (max(t[hi] - t[lo], 0.0) / a) ** (1.0 / b)
        pts = {p: _f_to_k(v) for p, v in d86.items()}
        note = "TBP -> ASTM D86, Daubert (1994) inverse"
    elif method == "riazi_daubert_1986":
        pts = {p: (curve.temperature_at(p) / a) ** (1.0 / b) for p, (a, b) in _RD86.items()}
        note = "TBP -> ASTM D86, Riazi & Daubert (1986) inverse"
    else:
        raise ValidationError(f"unknown TBP->D86 method '{method}' (choose {METHODS})")
    extrap = [p for p in (0, 100) if curve.is_extrapolated(p)]
    if extrap:
        issues.append(warning("DISTILLATION.EXTRAPOLATED",
                              f"TBP extrapolated at {extrap} % to compute D86 end points"))
    out = _new_curve(curve, CurveType.D86, pts, note, CurveBasis.VOLUME)
    return out, issues


# ----------------------------------------------------------------------------- Maxwell-Bonnell
def _mb_a(p_mmhg: float) -> float:
    lp = math.log10(p_mmhg)
    if p_mmhg >= 2.0:
        return (5.994296 - 0.972546 * lp) / (2663.129 - 95.76 * lp)
    return (6.761560 - 0.987672 * lp) / (3000.538 - 43.00 * lp)


def aet_from_subatmospheric(t_obs_k: float, pressure_pa: float) -> float:
    """Atmospheric-equivalent temperature [K] from vapour temperature at reduced pressure (Maxwell-Bonnell).

    AET = 748.1 A / (1/T + 0.3861 A - 0.00051606), P in mmHg, T in K; Watson K = 12 assumed.
    """
    if t_obs_k <= 0 or pressure_pa <= 0:
        raise ValidationError("temperature and pressure must be positive")
    a = _mb_a(pressure_pa / 133.322387415)
    return 748.1 * a / (1.0 / t_obs_k + 0.3861 * a - 0.00051606)


def subatmospheric_from_aet(aet_k: float, pressure_pa: float) -> float:
    """Inverse Maxwell-Bonnell: vapour temperature [K] at ``pressure_pa`` for a given AET."""
    if aet_k <= 0 or pressure_pa <= 0:
        raise ValidationError("temperature and pressure must be positive")
    a = _mb_a(pressure_pa / 133.322387415)
    return 1.0 / (748.1 * a / aet_k - 0.3861 * a + 0.00051606)


def d1160_to_aet(curve: DistillationCurve) -> DistillationCurve:
    if curve.curve_type != CurveType.D1160:
        raise ValidationError("expected a D1160 curve")
    if curve.pressure is None:
        return curve
    temps = tuple(aet_from_subatmospheric(t, curve.pressure) for t in curve.temperatures)
    note = (f"D1160 at {curve.pressure / 133.322387415:.3g} mmHg converted to AET (Maxwell-Bonnell, Kw = 12)")
    return DistillationCurve(CurveType.D1160, curve.basis, curve.percents, temps, None,
                             weakest_quality([curve.quality, DataQuality.CORRELATED]),
                             curve.source, curve.label, (*curve.notes, note), curve.supported_range)


def to_tbp(curve: DistillationCurve, method: str = "daubert_1994") -> tuple[DistillationCurve, list[Issue]]:
    """Convert any supported curve to a TBP curve (atmospheric-equivalent temperatures)."""
    ct = curve.curve_type
    if ct.is_true_boiling:
        if curve.pressure is not None:
            raise ValidationError("TBP curves must be reported as atmospheric-equivalent temperatures")
        return curve, []
    if ct == CurveType.D86:
        return d86_to_tbp(curve, method)
    if ct == CurveType.D5177:
        tbp = DistillationCurve(CurveType.TBP, curve.basis, curve.percents, curve.temperatures, None,
                                weakest_quality([curve.quality, DataQuality.ESTIMATED]), curve.source, curve.label,
                                (*curve.notes, "reported as 'ASTM D5177'; treated as vacuum-potstill TBP (AET)"),
                                curve.supported_range)
        return tbp, [warning("DISTILLATION.D5177_UNVERIFIED",
                             "curve labelled 'ASTM D5177': APB does not recognise this designation as a distillation "
                             "standard and treats the data as a vacuum-potstill TBP (D5236-equivalent, "
                             "atmospheric-equivalent temperatures). Confirm the test method.")]
    if ct == CurveType.D1160:
        aet = d1160_to_aet(curve)
        tbp = DistillationCurve(CurveType.TBP, aet.basis, aet.percents, aet.temperatures, None,
                                weakest_quality([aet.quality, DataQuality.ESTIMATED]), aet.source, aet.label,
                                (*aet.notes, "D1160 (AET) taken as equivalent to TBP"), aet.supported_range)
        return tbp, [warning("DISTILLATION.D1160_AS_TBP",
                             "D1160 AET used as TBP: acceptable above ~50 % distilled; the front end of a "
                             "D1160 curve is typically flatter than TBP (correction not applied)")]
    if ct in (CurveType.D2887, CurveType.D7169):
        tbp = DistillationCurve(CurveType.TBP, CurveBasis.MASS, curve.percents, curve.temperatures, None,
                                weakest_quality([curve.quality, DataQuality.CORRELATED]), curve.source,
                                curve.label, (*curve.notes, f"{ct.value} simulated distillation taken as TBP "
                                                            "(mass basis)"), curve.supported_range)
        return tbp, [info("DISTILLATION.SIMDIST_AS_TBP",
                          f"{ct.value} SimDist is calibrated with n-paraffins and approximates a mass-basis TBP; "
                          "deviations are largest for aromatic-rich samples")]
    raise ValidationError(f"no conversion available from {ct.value} to TBP; register the method first")
