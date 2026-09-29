"""Cut (product fraction) yields and properties from an assay.

A material with a distillation curve is characterized into slices; each cut
is the set of slices between its cut temperatures (TBP, atmospheric
equivalent). Cut properties are obtained by **blending the slices with the
same blending engine used everywhere else**, so e.g. cut viscosity uses
Refutas and cut sulfur is mass-weighted - consistency by construction.

Additional correlated properties (MeABP, Watson K, refractive index,
pseudo-critical constants, flash point, cetane index, heating value and -
only when no viscosity data exist - viscosity) are estimated and labelled
CORRELATED/ESTIMATED with low-to-medium confidence.

Yield uncertainty is estimated to first order from the uncertainty of the
TBP temperature at each cut point, propagated through the local slope of the
curve: u(Y) = sqrt(Σ (dX/dT · u_T)²).

Assumption: ideal (sharp) separation. Real fractionation produces
overlapping tails between adjacent cuts; a tail model is on the roadmap.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from apb.blending.engine import BlendComponent, BlendEngine, BlendOptions, BlendRecipe, PropertyResult
from apb.core.errors import APBError, InsufficientDataError, Issue, info, warning
from apb.core.provenance import (
    CalculationTrace,
    Conditions,
    Confidence,
    DataQuality,
    PropertyValue,
    Source,
    TraceInput,
    Uncertainty,
)
from apb.core.units import convert
from apb.correlations import petroleum as pc
from apb.distillation.characterization import SliceModel, characterize_curve
from apb.distillation.conversions import tbp_to_d86, to_tbp
from apb.distillation.curves import CurveBasis, CurveType, DistillationCurve
from apb.models.material import Material, MaterialCategory, PropertySet

# default engineering allowances for TBP temperature uncertainty (1-sigma, K) by data quality
TBP_TEMPERATURE_STD = {"measured": 3.0, "reference": 3.0, "calculated": 5.0, "correlated": 6.0,
                       "simulated": 6.0, "estimated": 15.0, "assumed": 15.0}

CUT_PRESETS: dict[str, list[tuple[str, float | None, float | None]]] = {
    # Typical crude-unit cut points (°C, TBP). Illustrative: adjust to the refinery's actual scheme.
    "atmospheric": [("Light ends (C4-)", None, 30.0), ("Light naphtha", 30.0, 80.0),
                    ("Heavy naphtha", 80.0, 180.0), ("Kerosene", 180.0, 240.0),
                    ("Diesel / AGO", 240.0, 350.0), ("Atmospheric residue", 350.0, None)],
    "full_range": [("Light ends (C4-)", None, 30.0), ("Light naphtha", 30.0, 80.0),
                   ("Heavy naphtha", 80.0, 180.0), ("Kerosene", 180.0, 240.0),
                   ("Diesel / AGO", 240.0, 350.0), ("Vacuum gas oil", 350.0, 550.0),
                   ("Vacuum residue", 550.0, None)],
}


@dataclass
class CutSpec:
    name: str
    t_start: float | None  # K, None = IBP
    t_end: float | None  # K, None = end point

    @staticmethod
    def from_celsius(name: str, start_c: float | None, end_c: float | None) -> CutSpec:
        return CutSpec(name, None if start_c is None else start_c + 273.15, None if end_c is None else end_c + 273.15)


@dataclass
class CutResult:
    name: str
    t_start: float
    t_end: float
    yield_vol: float
    yield_mass: float
    yield_vol_std: float | None
    cum_vol: float
    cum_mass: float
    properties: list[PropertyResult]
    material: Material
    tbp: DistillationCurve | None
    d86: DistillationCurve | None
    pseudo_component: dict[str, float]
    issues: list[Issue] = field(default_factory=list)
    open_start: bool = False  # starts at the initial boiling point (no lower cut point)
    open_end: bool = False  # runs to the end point (no upper cut point); t_end is then an extrapolated FBP

    def value(self, pid: str) -> float | None:
        for r in self.properties:
            if r.property_id == pid and r.value is not None:
                return r.value
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "t_start": self.t_start, "t_end": self.t_end, "yield_vol": self.yield_vol,
            "yield_mass": self.yield_mass, "yield_vol_std": self.yield_vol_std, "cum_vol": self.cum_vol,
            "cum_mass": self.cum_mass, "properties": [p.to_dict() for p in self.properties],
            "tbp": None if self.tbp is None else self.tbp.to_dict(),
            "d86": None if self.d86 is None else self.d86.to_dict(),
            "pseudo_component": self.pseudo_component, "issues": [i.to_dict() for i in self.issues],
            "open_start": self.open_start, "open_end": self.open_end,
        }


@dataclass
class CutAnalysis:
    material_id: str
    cuts: list[CutResult]
    slice_model: SliceModel
    tbp: DistillationCurve
    closure: list[dict[str, Any]]
    issues: list[Issue]

    def completed_tbp(self, step: float = 2.5) -> dict[str, Any]:
        """TBP evaluated over 0-100 % (°C) with points outside the measured range flagged as extrapolated."""
        n = round(100.0 / step)
        pcts = sorted({*(i * step for i in range(n + 1)), *self.tbp.percents})
        return {"basis": self.tbp.basis.value, "unit": "degC", "measured_range": [self.tbp.p_min, self.tbp.p_max],
                "points": [{"percent": p, "temperature": convert(self.tbp.temperature_at(p), "K", "degC"),
                            "extrapolated": self.tbp.is_extrapolated(p)} for p in pcts]}

    def to_dict(self) -> dict[str, Any]:
        sm = self.slice_model
        return {
            "material_id": self.material_id, "cuts": [c.to_dict() for c in self.cuts],
            "tbp": self.tbp.to_dict(), "tbp_completed": self.completed_tbp(),
            "closure": self.closure, "issues": [i.to_dict() for i in self.issues],
            "characterization": {"basis": sm.basis.value, "kw_constant": sm.kw_constant, "sg_whole": sm.sg_whole,
                                 "vabp": sm.vabp, "meabp": sm.meabp, "mw": sm.mw, "slices": len(sm.slices)},
        }


def _slice_material(material: Material, k: int, s: Any, sm: SliceModel, curves: dict[str, Any],
                    registry: Any) -> Material:
    props = PropertySet()
    sg_quality = DataQuality.ESTIMATED if sm.kw_constant is not None else DataQuality.CORRELATED
    props.add(PropertyValue("specific_gravity", s.sg, "-", sg_quality,
                            Confidence.LOW if s.extrapolated else Confidence.MEDIUM, method="slice SG"))
    props.add(PropertyValue("molecular_weight", s.mw, "g/mol", DataQuality.CORRELATED,
                            Confidence.LOW if (s.tb < 300 or s.tb > 850) else Confidence.MEDIUM,
                            method="Riazi-Daubert (1987)"))
    for pid, val in s.props.items():
        curve = curves[pid]
        ext = s.prop_extrapolated.get(pid, False)
        defn = registry.get(pid)
        if defn.check_hard_limits(val) is not None:
            continue
        props.add(PropertyValue(pid, val, curve.unit, DataQuality.ESTIMATED if ext else curve.quality,
                                Confidence.LOW if ext else Confidence.MEDIUM, conditions=Conditions(curve.temperature),
                                method="property distribution curve"))
    return Material(f"{material.id}.s{k}", f"{material.name} slice {k}", MaterialCategory.PSEUDO_COMPONENT,
                    material.phase, props, metadata={"vcf_class": material.vcf_class})


def analyze_cuts(material: Material, cuts: list[CutSpec], engine: BlendEngine | None = None, *,
                 step_k: float = 5.0, d86_method: str = "daubert_1994") -> CutAnalysis:
    engine = engine or BlendEngine()
    issues: list[Issue] = []
    src = material.curve("TBP", "D2892", "D5236", "D86", "D1160", "D2887", "D7169")
    if src is None:
        raise InsufficientDataError(f"{material.name}: a distillation curve is required for cut analysis",
                                    code="CUTS.NO_CURVE")
    tbp, iss = to_tbp(src, d86_method)
    issues.extend(iss)
    from apb.blending.basis import augment
    aug, _ = augment(material)
    sg = aug.value("specific_gravity")
    if sg is None:
        raise InsufficientDataError(f"{material.name}: SG/density/API is required for cut analysis",
                                    code="CUTS.NO_SG")
    sg_curve = material.property_curve("specific_gravity")
    other_curves = [c for c in material.property_curves if c.property_id != "specific_gravity"]
    for c in material.property_curves:
        issues.extend(c.validate())
    bounds = sorted({t for c in cuts for t in (c.t_start, c.t_end) if t is not None})
    sm = characterize_curve(tbp, sg, step_k=step_k, cut_points=bounds, sg_curve=sg_curve,
                            property_curves=other_curves)
    issues.extend(sm.issues)
    curves = {c.property_id: c for c in other_curves}
    t_lo_all, t_hi_all = sm.slices[0].t_lo, sm.slices[-1].t_hi
    sigma_t = TBP_TEMPERATURE_STD.get(tbp.quality.value, 6.0)

    results: list[CutResult] = []
    cum_v = cum_w = 0.0
    for spec in sorted(cuts, key=lambda c: -math.inf if c.t_start is None else c.t_start):
        sel = sm.select(spec.t_start, spec.t_end)
        t_s = t_lo_all if spec.t_start is None else spec.t_start
        t_e = t_hi_all if spec.t_end is None else spec.t_end
        cut_issues: list[Issue] = []
        if not sel:
            cut_issues.append(warning("CUTS.EMPTY", f"cut '{spec.name}' contains no material"))
            results.append(CutResult(spec.name, t_s, t_e, 0.0, 0.0, 0.0, cum_v, cum_w, [],
                                     Material(_cid(material.id, spec.name), spec.name, MaterialCategory.PRODUCT_CUT),
                                     None, None, {}, cut_issues, spec.t_start is None, spec.t_end is None))
            continue
        yv = sum(s.vol_frac for s in sel) * 100.0
        yw = sum(s.mass_frac for s in sel) * 100.0
        cum_v += yv
        cum_w += yw
        # ---- yield uncertainty from cut-point temperature uncertainty
        var = 0.0
        for t_cut in (spec.t_start, spec.t_end):
            if t_cut is None:
                continue
            h = 1.0
            slope = (tbp.percent_at(t_cut + h) - tbp.percent_at(t_cut - h)) / (2 * h)
            st = sigma_t if not tbp.is_extrapolated(tbp.percent_at(t_cut)) else TBP_TEMPERATURE_STD["estimated"]
            var += (slope * st) ** 2
        y_std = math.sqrt(var)
        # ---- blend slices
        slice_mats = [_slice_material(material, k, s, sm, curves, engine.registry) for k, s in enumerate(sel)]
        recipe = BlendRecipe(_cid(material.id, spec.name), spec.name,
                             [BlendComponent(m, s.mass_frac * 1000.0, "kg") for m, s in zip(slice_mats, sel,
                                                                                             strict=True)],
                             category=MaterialCategory.PRODUCT_CUT)
        br = engine.blend(recipe, BlendOptions(blend_distillation=False, uncertainty="linear"))
        props = [r for r in br.properties if r.property_id not in ("api_gravity",)]
        # re-add API from blended SG (kept by engine derivation)
        props += [r for r in br.properties if r.property_id == "api_gravity"]
        cut_issues.extend(i for i in br.issues if i.severity.rank >= 1 and i.code != "BLEND.NORMALIZED")
        # ---- cut curves (ideal sharp separation)
        tot_v = sum(s.vol_frac for s in sel)
        tot_w = sum(s.mass_frac for s in sel)
        pv, pw, tt = [0.0], [0.0], [sel[0].t_lo]
        for s in sel:
            pv.append(pv[-1] + s.vol_frac / tot_v * 100.0)
            pw.append(pw[-1] + s.mass_frac / tot_w * 100.0)
            tt.append(s.t_hi)
        pv[-1] = pw[-1] = 100.0
        cut_tbp = DistillationCurve(CurveType.TBP, CurveBasis.VOLUME, tuple(pv), tuple(tt), None,
                                    DataQuality.ESTIMATED, Source("calculation", method="sharp-cut slices"),
                                    spec.name, ("ideal sharp separation (no tails)",))
        cut_d86 = None
        extra: list[PropertyResult] = []
        sgc = br.value("specific_gravity")
        mwc = br.value("molecular_weight")
        tot_x = sum(s.mole_frac for s in sel)
        mabp = sum(s.mole_frac * s.tb for s in sel) / tot_x
        cabp = sum(s.vol_frac / tot_v * s.tb ** (1 / 3) for s in sel) ** 3
        meabp = 0.5 * (mabp + cabp)
        vabp = sum(s.vol_frac / tot_v * s.tb for s in sel)
        pseudo: dict[str, float] = {"vabp_K": vabp, "meabp_K": meabp}
        if len(sel) >= 2:
            try:
                cut_d86, iss = tbp_to_d86(cut_tbp, d86_method)
            except APBError as exc:  # pragma: no cover - defensive
                cut_issues.append(exc.to_issue())
        if sgc is not None:
            kw = pc.watson_k(meabp, sgc)
            extra.append(_corr("watson_k", "Watson K (MeABP)", kw, "-", "Kw = MeABP[°R]^(1/3)/SG", 0.1,
                               Confidence.MEDIUM, "Watson (UOP) definition with slice MeABP"))
            tc, pcrit = pc.critical_kesler_lee(meabp, sgc)
            pseudo.update({"sg": sgc, "tc_K": tc, "pc_Pa": pcrit, "kw": kw})
            pseudo["omega"] = pc.acentric_kesler_lee(meabp, tc, pcrit, kw)  # Kw supplied: always defined
            if mwc is not None:
                pseudo["mw"] = mwc
                if 70.0 <= mwc <= 300.0:
                    n = pc.refractive_index_riazi_daubert(meabp, sgc)
                    extra.append(_corr("refractive_index", "Refractive index nD20", n, "-",
                                       "Riazi-Daubert (1980/87) I(Tb,SG)", 0.005, Confidence.MEDIUM,
                                       "Riazi & Daubert (1987)"))
            if not any(r.property_id == "hhv" and r.value is not None for r in props):
                hhv = pc.hhv_cragoe(sgc)
                extra.append(_corr("hhv", "Higher heating value", hhv, "MJ/kg", "HHV = 22320 - 3780 SG² (Btu/lb)",
                                   0.01 * hhv, Confidence.MEDIUM, "Cragoe (1929), NBS Misc. Publ. 97"))
            api = 141.5 / sgc - 131.5
            if not any(r.property_id == "kinematic_viscosity" and r.value is not None for r in props):
                visc = _abbott_viscosity(kw, api, meabp)
                if visc is None:
                    cut_issues.append(info(
                        "CUT.VISCOSITY_NOT_ESTIMATED",
                        f"{spec.name}: no viscosity data and the Abbott (1971) correlation is outside its "
                        f"validity range (Kw {kw:.2f}, API {api:.1f}, MeABP {meabp - 273.15:.0f} °C); "
                        "measure viscosity for this cut", cut=spec.name))
                else:
                    for t_f, v in zip((100.0, 210.0), visc, strict=True):
                        r = _corr("kinematic_viscosity", f"Kinematic viscosity ({t_f:g} °F)", v, "mm2/s",
                                  "Abbott et al. (1971) from Kw and API", 0.2 * v, Confidence.LOW,
                                  "Abbott, Kaufmann & Domash (1971) via Riazi (2005)")
                        r.temperature = convert(t_f, "degF", "K")
                        extra.append(r)
            density15 = br.value("density", 288.15)
            if cut_d86 is not None:
                t10, t50, t90 = (cut_d86.temperature_at(p) for p in (10, 50, 90))
                pseudo.update({"d86_t10_K": t10, "d86_t50_K": t50, "d86_t90_K": t90})
                if 400.0 < t10 < 700.0:  # kerosene and heavier; not meaningful for naphtha/light ends
                    fp = pc.flash_point_riazi(t10)
                    if fp < t10:
                        extra.append(_corr("flash_point", "Flash point (estimated)", fp, "K",
                                           "1/TF = -0.024209 + 2.84947/T10 + 3.4254e-3 ln T10 (D86 T10)", 6.0,
                                           Confidence.LOW, "Riazi (2005), API method"))
                if density15 is not None and 780 <= density15 <= 900 and 180 <= t50 - 273.15 <= 360:
                    cr = pc.cetane_index_result(density15, t10 - 273.15, t50 - 273.15, t90 - 273.15)
                    extra.append(_corr("cetane_index", "Calculated cetane index", cr.value, "-",
                                       "ASTM D4737 Procedure A", 2.0, Confidence.MEDIUM, cr.reference))
        mat_props = br.material.properties.copy()
        for r in extra:
            if r.value is not None:
                mat_props.add(PropertyValue(r.property_id, r.value, r.unit, r.quality, r.confidence, r.uncertainty,
                                            Source("correlation", reference=r.reference), Conditions(r.temperature),
                                            r.rule_name))
        cut_mat = Material(_cid(material.id, spec.name), spec.name, MaterialCategory.PRODUCT_CUT, material.phase,
                           mat_props, distillation=[c for c in (cut_tbp, cut_d86) if c is not None],
                           metadata={"parent": material.id, "t_start_K": t_s, "t_end_K": t_e,
                                     "vcf_class": "refined"},
                           trace=CalculationTrace("cut", f"Cut {spec.name}", None,
                                                  "cut = Σ slices with T in [T_start, T_end)",
                                                  [TraceInput(material.name, None, None, None, material.id)],
                                                  {"t_start_K": t_s, "t_end_K": t_e, "slices": len(sel)}))
        results.append(CutResult(spec.name, t_s, t_e, yv, yw, y_std, cum_v, cum_w, props + extra, cut_mat,
                                 cut_tbp, cut_d86, pseudo, cut_issues, spec.t_start is None, spec.t_end is None))
    # ---- closure: slices recombined vs whole-material measurements
    closure: list[dict[str, Any]] = []
    total_v = sum(r.yield_vol for r in results)
    if abs(total_v - 100.0) > 0.01:
        issues.append(warning("CUTS.INCOMPLETE", f"cuts cover {total_v:.2f} vol% of the material (gaps or "
                                                 "overlaps in the cut scheme)"))
    if other_curves:
        all_mats = [_slice_material(material, k, s, sm, curves, engine.registry) for k, s in enumerate(sm.slices)]
        whole = engine.blend(BlendRecipe(material.id + ".recombined", "recombined",
                                         [BlendComponent(m, s.mass_frac * 1000.0, "kg")
                                          for m, s in zip(all_mats, sm.slices, strict=True)]),
                             BlendOptions(blend_distillation=False, uncertainty="none"))
        for c in other_curves:
            meas = aug.best(c.property_id, c.temperature)
            rec = whole.value(c.property_id, c.temperature)
            if meas is None or rec is None:
                continue
            dev = rec - meas.value
            rel = dev / meas.value * 100.0 if meas.value else None
            closure.append({"property_id": c.property_id, "whole_measured": meas.value, "recombined": rec,
                            "deviation": dev, "deviation_pct": rel})
            if rel is not None and abs(rel) > 10.0:
                issues.append(warning("CUTS.ASSAY_CLOSURE",
                                      f"{c.property_id}: distribution curve recombines to {rec:.4g} vs whole-material "
                                      f"{meas.value:.4g} ({rel:+.1f} %) - check assay consistency"))
    issues.append(info("CUTS.SHARP_SEPARATION", "cut properties assume ideal sharp separation at the cut points"))
    return CutAnalysis(material.id, results, sm, tbp, closure, issues)


def _cid(parent: str, name: str) -> str:
    safe = "".join(ch if ch.isalnum() else "_" for ch in name).strip("_")[:40] or "cut"
    return f"{parent}.{safe}"[:128]


# Abbott (1971) was fitted to distillate fractions. For residues (MeABP above the conventional 1000 °F /
# 538 °C vacuum cut point) it diverges by orders of magnitude, so it is gated on MeABP as well as on its
# stated Kw/API range, and the result must be physically ordered: 0.1 < ν(210 °F) < ν(100 °F) < 1e5 mm²/s.
ABBOTT_MAX_MEABP_K = 811.0


def _abbott_viscosity(kw: float, api: float, meabp: float) -> tuple[float, float] | None:
    if not (0 < api < 80 and 10 < kw < 13 and meabp <= ABBOTT_MAX_MEABP_K):
        return None
    v100, v210 = pc.viscosity_abbott(kw, api)
    if not (0.1 < v210 < v100 < 1e5):
        return None
    return v100, v210


def _corr(pid: str, name: str, value: float, unit: str, equation: str, std: float, conf: Confidence,
          reference: str) -> PropertyResult:
    return PropertyResult(pid, name, unit, value, "calculated", "correlation", reference, reference=reference,
                          equation=equation, quality=DataQuality.CORRELATED, confidence=conf,
                          uncertainty=Uncertainty(std=std, basis="correlation uncertainty (engineering judgement)"),
                          assumptions=["estimated by correlation from cut TBP/SG - replace with measurements"],
                          trace=CalculationTrace("correlation:" + pid, name, reference, equation))
