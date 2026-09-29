"""Distillation curve data model, validation and interpolation.

A :class:`DistillationCurve` stores (percent distilled, temperature) pairs in
K on a stated basis (volume or mass) for a stated test method. Interpolation
is monotone (PCHIP), so the interpolant never oscillates or reverses.
Extrapolation outside the measured range is explicit, uses the Riazi (1989)
generalized distribution model fitted to the data, and every extrapolated
value is reported as such.

Riazi distribution model (Riazi 2005, ASTM MNL50, Ch. 4):
    (T - T0)/T0 = [ (A/B) ln(1/(1-x)) ]^(1/B)
which is linear in  ln((T-T0)/T0)  vs  ln(ln(1/(1-x))).  T0 is found by a
bounded 1-D search with inner linear least squares.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from functools import cached_property

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.optimize import minimize_scalar

from apb.core.errors import InsufficientDataError, Issue, ValidationError, error, info, warning
from apb.core.numerics import isotonic_increasing, solve_monotone
from apb.core.provenance import Confidence, DataQuality, Source
from apb.core.units import convert


class CurveType(str, Enum):
    TBP = "TBP"  # true boiling point (generic; D2892 + D5236)
    D2892 = "D2892"  # TBP, 15 theoretical plates, atmospheric-equivalent temperatures
    D5236 = "D5236"  # vacuum potstill, atmospheric-equivalent temperatures
    D86 = "D86"  # atmospheric batch distillation of light/middle distillates
    D1160 = "D1160"  # reduced-pressure distillation of heavy fractions
    D2887 = "D2887"  # simulated distillation by GC (mass basis)
    D7169 = "D7169"  # high-temperature simulated distillation (mass basis)
    # Accepted because users report it; APB does not recognise ASTM D5177 as a distillation standard and
    # treats such curves as vacuum-potstill TBP data (D5236-equivalent AET) with a warning on every use.
    D5177 = "D5177"
    CUSTOM = "CUSTOM"

    @property
    def is_true_boiling(self) -> bool:
        return self in (CurveType.TBP, CurveType.D2892, CurveType.D5236)


# Order of preference when a material has several curves (true boiling first).
CURVE_PREFERENCE = ("TBP", "D2892", "D5236", "D5177", "D86", "D1160", "D2887", "D7169")


class CurveBasis(str, Enum):
    VOLUME = "volume"
    MASS = "mass"


DEFAULT_BASIS = {
    CurveType.D86: CurveBasis.VOLUME,
    CurveType.D1160: CurveBasis.VOLUME,
    CurveType.D2887: CurveBasis.MASS,
    CurveType.D7169: CurveBasis.MASS,
}

# The Riazi tail model diverges at 100 %: the practical end point is capped here.
PRACTICAL_END_FRACTION = 0.995


@dataclass(frozen=True)
class DistillationCurve:
    curve_type: CurveType
    basis: CurveBasis
    percents: tuple[float, ...]
    temperatures: tuple[float, ...]  # K
    pressure: float | None = None  # Pa; None = atmospheric / atmospheric-equivalent (AET)
    quality: DataQuality = DataQuality.MEASURED
    source: Source = field(default_factory=Source)
    label: str = ""
    notes: tuple[str, ...] = ()
    # Percent range backed by data when the stored points extend beyond it (e.g. a blend of curves whose tails
    # were extrapolated). None = the stored points are the data.
    supported_range: tuple[float, float] | None = None

    @staticmethod
    def from_points(curve_type: str | CurveType, points: list[tuple[float, float]], *, unit: str = "degC",
                    basis: str | CurveBasis | None = None, pressure: float | None = None,
                    pressure_unit: str = "Pa", quality: DataQuality = DataQuality.MEASURED,
                    source: Source | None = None, label: str = "",
                    supported_range: tuple[float, float] | None = None) -> DistillationCurve:
        """Build a curve from (percent, temperature) points in any temperature unit."""
        ct = CurveType(curve_type)
        b = CurveBasis(basis) if basis is not None else DEFAULT_BASIS.get(ct, CurveBasis.VOLUME)
        pts = sorted((float(p), convert(float(t), unit, "K")) for p, t in points)
        p_pa = None if pressure is None else convert(float(pressure), pressure_unit, "Pa")
        sr = None if supported_range is None else (float(supported_range[0]), float(supported_range[1]))
        curve = DistillationCurve(ct, b, tuple(p for p, _ in pts), tuple(t for _, t in pts), p_pa, quality,
                                  source or Source(), label, supported_range=sr)
        blocking = [i for i in curve.validate() if i.severity.rank >= 2]
        if blocking:
            raise ValidationError("; ".join(i.message for i in blocking), code="DISTILLATION.INVALID")
        return curve

    # ------------------------------------------------------------------ validation
    def validate(self) -> list[Issue]:
        issues: list[Issue] = []
        if len(self.percents) != len(self.temperatures):
            return [error("DISTILLATION.LENGTH", "percent and temperature lists differ in length")]
        if len(self.percents) < 2:
            issues.append(error("DISTILLATION.TOO_FEW", "at least two points are required"))
            return issues
        for p, t in zip(self.percents, self.temperatures, strict=True):
            if not (math.isfinite(p) and 0.0 <= p <= 100.0):
                issues.append(error("DISTILLATION.PERCENT_RANGE", f"percent {p} outside 0-100"))
            if not (math.isfinite(t) and t > 0.0):
                issues.append(error("DISTILLATION.TEMPERATURE", f"temperature {t} K is non-physical"))
        if issues:
            return issues
        if len(set(self.percents)) != len(self.percents):
            issues.append(error("DISTILLATION.DUPLICATE", "duplicate percent values"))
        for i in range(1, len(self.temperatures)):
            if self.temperatures[i] <= self.temperatures[i - 1]:
                issues.append(error(
                    "DISTILLATION.NOT_MONOTONIC",
                    f"temperature must increase with percent distilled: {self.temperatures[i] - 273.15:.1f} °C at "
                    f"{self.percents[i]:g} % is not above {self.temperatures[i - 1] - 273.15:.1f} °C "
                    "(use reconcile() to repair noisy data)"))
                break
        if self.curve_type == CurveType.D1160 and self.pressure is None:
            issues.append(info("DISTILLATION.D1160_AET", "D1160 curve without pressure is taken as already "
                                                         "converted to atmospheric-equivalent temperature"))
        if self.curve_type == CurveType.D86 and max(self.temperatures) > 673.15 + 30:
            issues.append(warning("DISTILLATION.D86_CRACKING",
                                  "D86 temperatures above ~400 °C risk thermal cracking; check data"))
        return issues

    def reconcile(self) -> tuple[DistillationCurve, list[Issue]]:
        """Return a monotone curve closest (least squares) to the data, plus a report of adjustments."""
        fixed = isotonic_increasing(self.temperatures)
        issues: list[Issue] = []
        # Strictly increasing: nudge ties by 0.01 K (well below any measurement resolution).
        for i in range(1, len(fixed)):
            if fixed[i] <= fixed[i - 1]:
                fixed[i] = fixed[i - 1] + 0.01
        for p, old, new in zip(self.percents, self.temperatures, fixed, strict=True):
            if abs(old - new) > 1e-9:
                issues.append(warning("DISTILLATION.RECONCILED",
                                      f"{p:g} %: {old - 273.15:.2f} °C adjusted to {new - 273.15:.2f} °C",
                                      percent=p, adjustment_K=new - old))
        curve = DistillationCurve(self.curve_type, self.basis, self.percents, tuple(fixed), self.pressure,
                                  DataQuality.ESTIMATED if issues else self.quality, self.source, self.label,
                                  (*self.notes, "reconciled by isotonic regression") if issues else self.notes,
                                  self.supported_range)
        return curve, issues

    # ------------------------------------------------------------------ interpolation
    @cached_property
    def model(self) -> CurveModel:
        return CurveModel(np.array(self.percents), np.array(self.temperatures))

    @property
    def p_min(self) -> float:
        return self.percents[0]

    @property
    def p_max(self) -> float:
        return self.percents[-1]

    def temperature_at(self, percent: float, *, allow_extrapolation: bool = True) -> float:
        if not 0.0 <= percent <= 100.0:
            raise ValidationError(f"percent {percent} outside 0-100")
        lo, hi = self.data_range
        if not allow_extrapolation and not (lo - 1e-9 <= percent <= hi + 1e-9):
            raise InsufficientDataError(
                f"{percent:g} % is outside the measured range {lo:g}-{hi:g} %",
                code="DISTILLATION.OUT_OF_RANGE")
        return self.model.temperature(percent)

    def percent_at(self, temperature_k: float) -> float:
        """Cumulative percent distilled at ``temperature_k`` (0 below IBP, 100 above end point)."""
        return self.model.percent(temperature_k)

    @property
    def data_range(self) -> tuple[float, float]:
        """Percent range backed by data (the supported range if set, else the stored points)."""
        return self.supported_range or (self.p_min, self.p_max)

    def is_extrapolated(self, percent: float) -> bool:
        lo, hi = self.data_range
        return percent < lo - 1e-9 or percent > hi + 1e-9

    def completed(self, percents: tuple[float, ...] = (0, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100)
                  ) -> DistillationCurve:
        """Return a curve evaluated at standard percents (tails extrapolated and flagged)."""
        pts = sorted(set(percents) | set(self.percents))
        temps = tuple(self.temperature_at(p) for p in pts)
        extrap = [p for p in pts if self.is_extrapolated(p)]
        notes = self.notes + ((f"extrapolated (Riazi distribution) at {', '.join(f'{p:g}' for p in extrap)} %",)
                              if extrap else ())
        return DistillationCurve(self.curve_type, self.basis, tuple(pts), temps, self.pressure,
                                 DataQuality.ESTIMATED if extrap else self.quality, self.source, self.label, notes,
                                 self.data_range if extrap else self.supported_range)

    def smoothed(self) -> DistillationCurve:
        """Replace data by the fitted Riazi distribution (smoothing noisy data)."""
        fit = self.model.fit
        if fit is None:
            raise InsufficientDataError("smoothing needs at least 3 interior points", code="DISTILLATION.TOO_FEW")
        temps = tuple(fit.temperature(p) for p in self.percents)
        return DistillationCurve(self.curve_type, self.basis, self.percents, temps, self.pressure,
                                 DataQuality.ESTIMATED, self.source, self.label,
                                 (*self.notes, f"smoothed with Riazi distribution (RMS {fit.rms:.2f} K)"),
                                 self.supported_range)

    def confidence_at(self, percent: float) -> Confidence:
        if not self.is_extrapolated(percent):
            return Confidence.HIGH if self.quality == DataQuality.MEASURED else Confidence.MEDIUM
        return Confidence.LOW

    def to_dict(self, unit: str = "degC") -> dict:
        return {
            "curve_type": self.curve_type.value,
            "basis": self.basis.value,
            "points": [[p, convert(t, "K", unit)] for p, t in zip(self.percents, self.temperatures, strict=True)],
            "unit": unit,
            "pressure_pa": self.pressure,
            "quality": self.quality.value,
            "label": self.label,
            "notes": list(self.notes),
            "source": self.source.to_dict(),
            "supported_range": None if self.supported_range is None else list(self.supported_range),
        }


@dataclass(frozen=True)
class RiaziFit:
    t0: float
    c0: float
    c1: float
    rms: float

    @property
    def a(self) -> float:
        b = self.b
        return b * math.exp(self.c0 * b)

    @property
    def b(self) -> float:
        return 1.0 / self.c1

    def temperature(self, percent: float) -> float:
        x = min(max(percent / 100.0, 0.0), PRACTICAL_END_FRACTION)
        if x <= 0.0:
            return self.t0
        xx = math.log(math.log(1.0 / (1.0 - x)))
        return self.t0 * (1.0 + math.exp(self.c0 + self.c1 * xx))


def fit_riazi(percents: np.ndarray, temps: np.ndarray) -> RiaziFit | None:
    mask = (percents > 0.0) & (percents < 100.0)
    p, t = percents[mask], temps[mask]
    if p.size < 3:
        return None
    x = np.log(np.log(1.0 / (1.0 - p / 100.0)))
    t_min = float(t.min())

    def inner(t0: float) -> tuple[float, float, float]:
        y = np.log((t - t0) / t0)
        c1, c0 = np.polyfit(x, y, 1)
        pred = t0 * (1.0 + np.exp(c0 + c1 * x))
        return float(np.sum((pred - t) ** 2)), float(c0), float(c1)

    res = minimize_scalar(lambda t0: inner(t0)[0], bounds=(0.3 * t_min, t_min - 0.5), method="bounded",
                          options={"xatol": 1e-4})
    sse, c0, c1 = inner(float(res.x))
    if not (c1 > 0 and math.isfinite(sse)):
        return None
    return RiaziFit(float(res.x), c0, c1, math.sqrt(sse / p.size))


class CurveModel:
    """Monotone interpolation inside the data, Riazi-model tails outside."""

    def __init__(self, percents: np.ndarray, temps: np.ndarray) -> None:
        self.p = percents
        self.t = temps
        self._pchip = PchipInterpolator(percents, temps, extrapolate=False)
        self.fit = fit_riazi(percents, temps)

    def temperature(self, percent: float) -> float:
        p_lo, p_hi = float(self.p[0]), float(self.p[-1])
        if p_lo <= percent <= p_hi:
            return float(self._pchip(percent))
        if self.fit is not None:
            anchor = p_lo if percent < p_lo else p_hi
            anchor_t = float(self.t[0] if percent < p_lo else self.t[-1])
            val = self.fit.temperature(percent) + (anchor_t - self.fit.temperature(anchor))
            # Guarantee monotonic continuation even for a poorly fitting model.
            if percent < p_lo:
                return min(val, anchor_t - 1e-6 * (p_lo - percent))
            return max(val, anchor_t + 1e-6 * (percent - p_hi))
        # Linear continuation of the end segment (fallback for sparse data).
        if percent < p_lo:
            slope = (self.t[1] - self.t[0]) / (self.p[1] - self.p[0])
            return float(max(self.t[0] - slope * (p_lo - percent), 1.0))
        slope = (self.t[-1] - self.t[-2]) / (self.p[-1] - self.p[-2])
        return float(self.t[-1] + slope * (percent - p_hi))

    def percent(self, temperature: float) -> float:
        t0, t100 = self.temperature(0.0), self.temperature(100.0)
        if temperature <= t0:
            return 0.0
        if temperature >= t100:
            return 100.0
        return solve_monotone(self.temperature, temperature, 0.0, 100.0, xtol=1e-9)
