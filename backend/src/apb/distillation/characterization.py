"""Characterization of a TBP curve into narrow boiling slices (pseudo-components).

Each slice k between temperatures T_k and T_{k+1} receives:

* its fraction on the curve basis, from the cumulative curve;
* a normal boiling point Tb_k = T at the slice mid-percent;
* a specific gravity, from an assay density distribution curve if supplied,
  otherwise from the **constant Watson-K assumption** SG_k = Tb_k[°R]^(1/3)/Kw,
  where Kw is solved in closed form so the slices reproduce the whole-material
  SG exactly (volume basis: Kw = Σ v_k Tb_k^(1/3) / SG; mass basis:
  Kw = 1 / (SG Σ w_k Tb_k^(-1/3)));
* the other basis fractions (mass <-> volume via SG_k, mole via MW_k);
* a molecular weight from Riazi-Daubert (1987);
* property values from property distribution curves (value at slice mid-percent).

Limitations (reported as issues): constant Kw is poor for light ends (< C5)
and for residues; Riazi-Daubert MW is extrapolated outside Tb 300-850 K.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from apb.core.errors import InsufficientDataError, Issue, ValidationError, info, warning
from apb.correlations import petroleum as pc
from apb.distillation.curves import CurveBasis, DistillationCurve

WATER_DENSITY_60F = pc.WATER_DENSITY_60F


@dataclass
class Slice:
    t_lo: float
    t_hi: float
    tb: float
    vol_frac: float
    mass_frac: float
    mole_frac: float
    sg: float
    mw: float
    mid_vol_pct: float
    mid_mass_pct: float
    extrapolated: bool
    props: dict[str, float] = field(default_factory=dict)
    prop_extrapolated: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"t_lo": self.t_lo, "t_hi": self.t_hi, "tb": self.tb, "vol_frac": self.vol_frac,
                "mass_frac": self.mass_frac, "mole_frac": self.mole_frac, "sg": self.sg, "mw": self.mw,
                "mid_vol_pct": self.mid_vol_pct, "mid_mass_pct": self.mid_mass_pct,
                "extrapolated": self.extrapolated, "props": dict(self.props)}


@dataclass
class SliceModel:
    slices: list[Slice]
    basis: CurveBasis
    sg_whole: float
    kw_constant: float | None
    issues: list[Issue] = field(default_factory=list)

    # ---------------------------------------------------------------- average boiling points (K)
    @property
    def vabp(self) -> float:
        return sum(s.vol_frac * s.tb for s in self.slices)

    @property
    def wabp(self) -> float:
        return sum(s.mass_frac * s.tb for s in self.slices)

    @property
    def mabp(self) -> float:
        return sum(s.mole_frac * s.tb for s in self.slices)

    @property
    def cabp(self) -> float:
        return sum(s.vol_frac * s.tb ** (1.0 / 3.0) for s in self.slices) ** 3

    @property
    def meabp(self) -> float:
        return 0.5 * (self.mabp + self.cabp)

    @property
    def mw(self) -> float:
        return 1.0 / sum(s.mass_frac / s.mw for s in self.slices)

    def select(self, t_lo: float | None, t_hi: float | None, tol: float = 1e-6) -> list[Slice]:
        lo = -math.inf if t_lo is None else t_lo
        hi = math.inf if t_hi is None else t_hi
        return [s for s in self.slices if s.t_lo >= lo - tol and s.t_hi <= hi + tol]


def _grid(t0: float, t_end: float, step: float, cut_points: list[float]) -> list[float]:
    pts = set(np.arange(t0, t_end, step).tolist())
    pts.update(t for t in cut_points if t0 < t < t_end)
    pts.update([t0, t_end])
    out = sorted(pts)
    # merge boundaries closer than 1e-6 K
    merged = [out[0]]
    for t in out[1:]:
        if t - merged[-1] > 1e-6:
            merged.append(t)
    return merged


def characterize_curve(tbp: DistillationCurve, sg_whole: float, *, step_k: float = 10.0,
                       cut_points: list[float] | None = None, sg_curve: object | None = None,
                       property_curves: list | None = None, normalize_sg_curve: bool = True) -> SliceModel:
    """Slice a TBP curve. ``sg_curve`` is a PropertyCurve of specific gravity vs mid-percent (optional)."""
    if not tbp.curve_type.is_true_boiling:
        raise ValidationError("characterization requires a TBP curve (convert first)")
    if not (sg_whole > 0 and math.isfinite(sg_whole)):
        raise InsufficientDataError("whole-material specific gravity is required for characterization",
                                    code="CHARACTERIZATION.NO_SG")
    if step_k <= 0:
        raise ValidationError("slice step must be positive")
    issues: list[Issue] = []
    t0, t_end = tbp.temperature_at(0.0), tbp.temperature_at(100.0)
    grid = _grid(t0, t_end, step_k, cut_points or [])
    cum = [tbp.percent_at(t) for t in grid]
    cum[0], cum[-1] = 0.0, 100.0
    raw: list[tuple[float, float, float, float, bool]] = []  # t_lo, t_hi, frac, tb, extrapolated
    for (a, b), (ca, cb) in zip(zip(grid, grid[1:], strict=False), zip(cum, cum[1:], strict=False), strict=True):
        f = (cb - ca) / 100.0
        if f <= 1e-12:
            continue
        mid = 0.5 * (ca + cb)
        raw.append((a, b, f, tbp.temperature_at(mid), tbp.is_extrapolated(mid)))
    fr = np.array([r[2] for r in raw])
    fr = fr / fr.sum()
    tb = np.array([r[3] for r in raw])
    tb_r13 = (tb * 1.8) ** (1.0 / 3.0)
    basis = tbp.basis
    kw = None
    if sg_curve is not None:
        mids = np.cumsum(fr) * 100.0 - fr * 50.0
        sg = np.array([sg_curve.value_at(float(m))[0] for m in mids])  # type: ignore[attr-defined]
        if getattr(sg_curve, "basis", basis) != basis:
            issues.append(warning("CHARACTERIZATION.SG_CURVE_BASIS",
                                  "SG curve basis differs from TBP basis; mid-percents used as-is"))
        recombined = float(np.dot(fr, sg)) if basis == CurveBasis.VOLUME else 1.0 / float(np.dot(fr, 1.0 / sg))
        dev = recombined / sg_whole - 1.0
        if abs(dev) > 0.005:
            issues.append(warning("CHARACTERIZATION.SG_CLOSURE",
                                  f"density curve recombines to SG {recombined:.4f} vs whole {sg_whole:.4f} "
                                  f"({dev * 100:+.2f} %)" + ("; curve scaled to close" if normalize_sg_curve else "")))
        if normalize_sg_curve:
            sg = sg / (1.0 + dev)
    else:
        if basis == CurveBasis.VOLUME:
            kw = float(np.dot(fr, tb_r13)) / sg_whole
        else:
            kw = 1.0 / (sg_whole * float(np.dot(fr, 1.0 / tb_r13)))
        sg = tb_r13 / kw
        issues.append(info("CHARACTERIZATION.CONSTANT_KW",
                           f"slice SG from constant Watson K = {kw:.3f} (closed-form, reproduces whole SG); "
                           "approximate for light ends and residue"))
    if basis == CurveBasis.VOLUME:
        v = fr
        w = v * sg / float(np.dot(v, sg))
    else:
        w = fr
        v = (w / sg) / float(np.sum(w / sg))
    mw = np.array([pc.mw_riazi_daubert_1987(float(t), float(s)) for t, s in zip(tb, sg, strict=True)])
    out_of_range = int(np.sum((tb < 300.0) | (tb > 850.0)))
    if out_of_range:
        issues.append(warning("CHARACTERIZATION.MW_EXTRAPOLATED",
                              f"{out_of_range} slice(s) outside the 300-850 K range of the Riazi-Daubert MW "
                              "correlation (light ends / residue): their MW is extrapolated"))
    n = w / mw
    x = n / n.sum()
    cum_v = np.cumsum(v) * 100.0 - v * 50.0
    cum_w = np.cumsum(w) * 100.0 - w * 50.0
    slices = [Slice(raw[k][0], raw[k][1], float(tb[k]), float(v[k]), float(w[k]), float(x[k]), float(sg[k]),
                    float(mw[k]), float(cum_v[k]), float(cum_w[k]), raw[k][4]) for k in range(len(raw))]
    extrap_share = sum(s.vol_frac for s in slices if s.extrapolated)
    if extrap_share > 0.0:
        issues.append(warning("CHARACTERIZATION.EXTRAPOLATED_SHARE",
                              f"{extrap_share * 100:.1f} vol% of the material lies in extrapolated curve tails; "
                              "properties of those slices have low confidence"))
    for curve in property_curves or []:
        for s in slices:
            mid = s.mid_vol_pct if curve.basis == CurveBasis.VOLUME else s.mid_mass_pct
            val, ext = curve.value_at(mid, log_interp=curve.property_id in _LOG_INTERP)
            s.props[curve.property_id] = val
            s.prop_extrapolated[curve.property_id] = ext
    return SliceModel(slices, basis, sg_whole, kw, issues)


# properties whose distribution is better interpolated in log space
_LOG_INTERP = {"kinematic_viscosity", "vanadium", "nickel", "iron", "sodium", "nitrogen", "sulfur",
               "conradson_carbon", "micro_carbon_residue", "asphaltenes"}
