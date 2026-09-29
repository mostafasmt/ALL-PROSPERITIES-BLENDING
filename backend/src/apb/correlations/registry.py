"""Registry of property estimators ("estimate the missing properties of a material").

An :class:`Estimator` computes one or more properties from other properties of the same material with a
published correlation or an exact relation. Estimators never overwrite existing data: they only fill gaps,
and every estimate carries the method, reference, inputs, quality (``calculated`` for exact relations,
``correlated`` for empirical correlations), confidence and uncertainty.

The built-in set covers density/SG/API, Watson K, molecular weight, critical constants, acentric factor,
refractive index, heating values, cetane index, flash point, viscosity conversions and gas properties.
Plugins register more (``PluginAPI.correlations.register``) without touching this module.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from apb.core.errors import APBError, ValidationError
from apb.core.provenance import Confidence, DataQuality, PropertyValue
from apb.correlations import petroleum as pc
from apb.models.material import Material, MaterialCategory, Phase, PropertySet

T15, T40, T100 = 288.15, 313.15, 373.15
R = 8.314462618
P_ATM = 101325.0
M_AIR = 28.9647


@dataclass(frozen=True)
class Estimate:
    property_id: str
    value: float
    unit: str  # canonical unit of the property
    estimator: str
    method: str
    reference: str
    quality: DataQuality
    confidence: Confidence
    std: float | None
    inputs: tuple[tuple[str, float, str], ...]
    temperature: float | None = None
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"property_id": self.property_id, "value": self.value, "unit": self.unit, "estimator": self.estimator,
                "method": self.method, "reference": self.reference, "quality": self.quality.value,
                "confidence": self.confidence.label, "uncertainty": self.std, "temperature": self.temperature,
                "inputs": [{"property_id": p, "value": v, "unit": u} for p, v, u in self.inputs],
                "notes": list(self.notes)}


class EstimationContext:
    """Read access to a material's best values (data + estimates made so far in this run)."""

    def __init__(self, material: Material, props: PropertySet) -> None:
        self.material = material
        self.props = props

    def pv(self, pid: str, t: float | None = None) -> PropertyValue | None:
        return self.props.best(pid, t) if t is not None else self.props.best(pid)

    def value(self, pid: str, t: float | None = None) -> float | None:
        p = self.pv(pid, t)
        return None if p is None else p.value

    def has(self, pid: str, t: float | None = None) -> bool:
        if t is None:
            return self.props.has(pid)
        return self.props.best(pid, t) is not None

    def is_gas(self) -> bool:
        return self.material.phase == Phase.GAS

    def is_petroleum_fraction(self) -> bool:
        return self.material.category not in (MaterialCategory.PURE_COMPONENT, MaterialCategory.GAS,
                                              MaterialCategory.WATER, MaterialCategory.CATALYST,
                                              MaterialCategory.SOLID) and not self.is_gas()

    def d86(self) -> dict[float, float] | None:
        """D86 10/50/90 % temperatures [K] from scalar properties or a curve (TBP converted if in D86 range)."""
        scal = {10.0: self.value("d86_t10"), 50.0: self.value("d86_t50"), 90.0: self.value("d86_t90")}
        if all(v is not None for v in scal.values()):
            return scal  # type: ignore[return-value]
        c = self.material.curve("D86")
        if c is None:
            tbp = self.material.curve("TBP", "D2892", "D5236")
            if tbp is None or tbp.temperature_at(95.0) > 693.15:
                return None
            from apb.distillation.conversions import tbp_to_d86
            try:
                c, _ = tbp_to_d86(tbp)
            except APBError:
                return None
        return {p: c.temperature_at(p) for p in (10.0, 50.0, 90.0)}

    def boiling_point(self) -> tuple[float, str] | None:
        """Characteristic boiling point [K]: Tb of a pure compound, else TBP 50 % of the curve."""
        tb = self.value("normal_boiling_point")
        if tb is not None:
            return tb, "normal boiling point"
        c = self.material.curve("TBP", "D2892", "D5236", "D86", "D1160", "D2887", "D7169")
        if c is None:
            return None
        from apb.distillation.conversions import to_tbp
        try:
            tbp, _ = to_tbp(c)
        except APBError:
            return None
        return tbp.temperature_at(50.0), "TBP 50 % (approximation of the mean average boiling point)"


EstimatorFn = Callable[[EstimationContext], list[Estimate]]


@dataclass(frozen=True)
class Estimator:
    id: str
    name: str
    targets: tuple[str, ...]
    requires: tuple[str, ...]
    fn: EstimatorFn
    reference: str
    applies_to: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "targets": list(self.targets), "requires": list(self.requires),
                "reference": self.reference, "applies_to": self.applies_to}


@dataclass
class CorrelationRegistry:
    _items: dict[str, Estimator] = field(default_factory=dict)

    def register(self, est: Estimator, *, replace: bool = False) -> None:
        if est.id in self._items and not replace:
            raise ValidationError(f"estimator '{est.id}' already registered")
        self._items[est.id] = est

    def get(self, est_id: str) -> Estimator:
        return self._items[est_id]

    def all(self) -> list[Estimator]:
        return list(self._items.values())

    def for_target(self, pid: str) -> list[Estimator]:
        return [e for e in self._items.values() if pid in e.targets]


# ------------------------------------------------------------------------------------------ built-ins
def _mk(ctx: EstimationContext, est: str, pid: str, value: float, unit: str, method: str, reference: str,
        inputs: list[str], *, quality: DataQuality = DataQuality.CORRELATED, confidence: Confidence = Confidence.MEDIUM,
        std: float | None = None, rel: float | None = None, t: float | None = None,
        notes: tuple[str, ...] = ()) -> Estimate:
    ins = []
    for p in inputs:
        pv = ctx.pv(p)
        if pv is not None:
            ins.append((p, pv.value, pv.unit))
    s = std if std is not None else (abs(value) * rel if rel is not None else None)
    return Estimate(pid, value, unit, est, method, reference, quality, confidence, s, tuple(ins), t, notes)


def _density_relations(ctx: EstimationContext) -> list[Estimate]:
    if ctx.is_gas():
        return []
    from apb.blending.basis import augment
    derived, _ = augment(ctx.material)
    out = []
    for pid in ("density", "specific_gravity", "api_gravity"):
        t = T15 if pid == "density" else None
        if ctx.has(pid, t):
            continue
        pv = derived.best(pid, t) if t else derived.best(pid)
        if pv is not None and pv.source.kind == "calculation":
            out.append(_mk(ctx, "density_relations", pid, pv.value, pv.unit, pv.method or "",
                           "ASTM D1250-80 / API definitions", ["density", "specific_gravity", "api_gravity"],
                           quality=pv.quality, confidence=pv.confidence,
                           std=None if pv.uncertainty is None else pv.uncertainty.std, t=t))
    return out


def _gas_basic(ctx: EstimationContext) -> list[Estimate]:
    mw = ctx.value("molecular_weight")
    if not ctx.is_gas() or mw is None:
        return []
    out = []
    if not ctx.has("gas_relative_density"):
        out.append(_mk(ctx, "gas_ideal", "gas_relative_density", mw / M_AIR, "-", "d = M / M_air",
                       "ideal gas; M_air = 28.9647 g/mol (ISO 6976)", ["molecular_weight"],
                       quality=DataQuality.CALCULATED, confidence=Confidence.HIGH, rel=0.005,
                       notes=("ideal-gas relative density; real-gas correction below 0.5 % at 1 atm "
                              "for most fuel gases",)))
    if not ctx.has("density", T15):
        rho = P_ATM * mw / 1000.0 / (R * T15)
        out.append(_mk(ctx, "gas_ideal", "density", rho, "kg/m3", "ρ = p M / (R T) at 15 °C, 101.325 kPa",
                       "ideal gas law", ["molecular_weight"], quality=DataQuality.CALCULATED,
                       confidence=Confidence.MEDIUM, rel=0.01, t=T15,
                       notes=("ideal gas; heavy or polar gases deviate by more than 1 %",)))
    return out


def _characterisation(ctx: EstimationContext) -> list[Estimate]:
    """Watson K, MW, Tc, Pc, omega and refractive index from a boiling point and SG (Riazi-Daubert, Kesler-Lee)."""
    sg = ctx.value("specific_gravity")
    bp = ctx.boiling_point()
    if sg is None or bp is None or ctx.is_gas():
        return []
    tb, basis = bp
    note = () if basis == "normal boiling point" else (f"boiling point: {basis}",)
    ins = ["specific_gravity", "normal_boiling_point"]
    out: list[Estimate] = []
    kw = ctx.value("watson_k") or pc.watson_k(tb, sg)
    if not ctx.has("watson_k"):
        out.append(_mk(ctx, "characterisation", "watson_k", kw, "-", "Kw = Tb[°R]^(1/3) / SG", "Watson (UOP 375)",
                       ins, rel=0.01, notes=note))
    if not ctx.has("molecular_weight"):
        r = pc.mw_result(tb, sg)
        out.append(_mk(ctx, "characterisation", "molecular_weight", r.value, "g/mol", r.method, r.reference, ins,
                       confidence=r.confidence, rel=0.05 if r.in_range else 0.15,
                       notes=note + tuple(i.message for i in r.issues)))
    tc = ctx.value("critical_temperature")
    pcrit_kpa = ctx.value("critical_pressure")
    if tc is None or pcrit_kpa is None:
        tc_e, pc_e = pc.critical_kesler_lee(tb, sg)
        if tc is None:
            tc = tc_e
            out.append(_mk(ctx, "characterisation", "critical_temperature", tc_e, "K", "Kesler-Lee (1976)",
                           "Kesler & Lee, Hydrocarbon Processing 55(3) 1976", ins, rel=0.01, notes=note))
        if pcrit_kpa is None:
            pcrit_kpa = pc_e / 1000.0
            out.append(_mk(ctx, "characterisation", "critical_pressure", pc_e / 1000.0, "kPa", "Kesler-Lee (1976)",
                           "Kesler & Lee, Hydrocarbon Processing 55(3) 1976", ins, rel=0.05, notes=note))
    if not ctx.has("acentric_factor"):
        try:
            w = pc.acentric_kesler_lee(tb, tc, pcrit_kpa * 1000.0, kw=kw)
            out.append(_mk(ctx, "characterisation", "acentric_factor", w, "-", "Kesler-Lee (1976)",
                           "Kesler & Lee, Hydrocarbon Processing 55(3) 1976", ins, std=0.02, notes=note))
        except APBError:
            pass
    mw = ctx.value("molecular_weight") or pc.mw_riazi_daubert_1987(tb, sg)
    if not ctx.has("refractive_index") and 70.0 <= mw <= 300.0 and ctx.material.category != MaterialCategory.WATER:
        n = pc.refractive_index_riazi_daubert(tb, sg)
        out.append(_mk(ctx, "characterisation", "refractive_index", n, "-", "Riazi-Daubert (1980/87) I(Tb, SG)",
                       "Riazi & Daubert (1987)", ins, std=0.005, notes=note))
    return out


def _heating_values(ctx: EstimationContext) -> list[Estimate]:
    out = []
    hhv = ctx.value("hhv")
    c, h = ctx.value("carbon"), ctx.value("hydrogen")
    if hhv is None and c is not None and h is not None:
        s, o, n, ash = (ctx.value(p) or 0.0 for p in ("sulfur", "oxygen", "nitrogen", "ash_content"))
        try:
            hhv = pc.hhv_channiwala_parikh(c, h, s, o, n, ash)
            out.append(_mk(ctx, "heating_values", "hhv", hhv, "MJ/kg",
                           "Channiwala-Parikh (2002) from elemental analysis",
                           "Channiwala & Parikh, Fuel 81 (2002) 1051", ["carbon", "hydrogen", "sulfur", "oxygen",
                                                                          "nitrogen", "ash_content"], rel=0.0145))
        except APBError:
            hhv = None
    if hhv is None and ctx.is_petroleum_fraction():
        sg = ctx.value("specific_gravity")
        if sg is not None and 0.6 < sg < 1.1:
            hhv = pc.hhv_cragoe(sg)
            out.append(_mk(ctx, "heating_values", "hhv", hhv, "MJ/kg", "Cragoe (1929): HHV = 22320 - 3780 SG² (Btu/lb)",
                           "Cragoe, NBS Misc. Publ. 97 (1929)", ["specific_gravity"], rel=0.01,
                           notes=("petroleum liquids only; no sulfur/water correction",)))
    if not ctx.has("lhv") and hhv is not None and h is not None:
        water = ctx.value("water_content") or 0.0
        lhv = pc.lhv_from_hhv(hhv, h, water)
        out.append(_mk(ctx, "heating_values", "lhv", lhv, "MJ/kg", "LHV = HHV - h_fg(25 °C)·(8.936·H + water)",
                       "latent heat of water 2.4417 MJ/kg (IAPWS)", ["hhv", "hydrogen", "water_content"],
                       quality=DataQuality.CALCULATED, confidence=Confidence.HIGH, rel=0.005))
    return out


def _fuel_quality(ctx: EstimationContext) -> list[Estimate]:
    out = []
    ron, mon = ctx.value("ron"), ctx.value("mon")
    if ron is not None and mon is not None:
        if not ctx.has("aki"):
            out.append(_mk(ctx, "fuel_quality", "aki", (ron + mon) / 2, "-", "(RON + MON) / 2", "definition",
                           ["ron", "mon"], quality=DataQuality.CALCULATED, confidence=Confidence.HIGH, std=0.0))
        if not ctx.has("octane_sensitivity"):
            out.append(_mk(ctx, "fuel_quality", "octane_sensitivity", ron - mon, "-", "RON - MON", "definition",
                           ["ron", "mon"], quality=DataQuality.CALCULATED, confidence=Confidence.HIGH, std=0.0))
    c, h = ctx.value("carbon"), ctx.value("hydrogen")
    if c is not None and h is not None and h > 0 and not ctx.has("carbon_hydrogen_ratio"):
        out.append(_mk(ctx, "fuel_quality", "carbon_hydrogen_ratio", c / h, "-", "C/H = wt% C / wt% H", "definition",
                       ["carbon", "hydrogen"], quality=DataQuality.CALCULATED, confidence=Confidence.HIGH, std=0.0))
    d86 = ctx.d86()
    rho = ctx.value("density", T15)
    if d86 is not None and rho is not None and not ctx.has("cetane_index"):
        t10, t50, t90 = (d86[p] - 273.15 for p in (10.0, 50.0, 90.0))
        if 780 <= rho <= 900 and 180 <= t50 <= 360:
            r = pc.cetane_index_result(rho, t10, t50, t90)
            out.append(_mk(ctx, "fuel_quality", "cetane_index", r.value, "-", "ASTM D4737 procedure A", r.reference,
                           ["density", "d86_t10", "d86_t50", "d86_t90"], confidence=r.confidence, std=2.0))
    if d86 is not None and not ctx.has("flash_point") and 400.0 < d86[10.0] < 700.0:
        fp = pc.flash_point_riazi(d86[10.0])
        if fp < d86[10.0]:
            out.append(_mk(ctx, "fuel_quality", "flash_point", fp, "K", "Riazi (2005) from D86 T10",
                           "Riazi, ASTM MNL50 (2005), API method", ["d86_t10"], confidence=Confidence.LOW, std=6.0,
                           notes=("screening estimate - never use for safety classification",)))
    return out


def _viscosity(ctx: EstimationContext) -> list[Estimate]:
    out: list[Estimate] = []
    kin = [(pv.conditions.temperature, pv.value) for pv in ctx.props.all("kinematic_viscosity")
           if pv.conditions.temperature is not None]
    temps = sorted({round(t, 2) for t, _ in kin})
    if len(temps) >= 2:  # ASTM D341 to the standard reporting temperatures
        pts = sorted({round(t, 2): v for t, v in kin}.items())
        for t in (T40, T100):
            if not ctx.has("kinematic_viscosity", t):
                r = pc.viscosity_at_temperature(pts, t)
                out.append(_mk(ctx, "viscosity", "kinematic_viscosity", r.value, "mm2/s", r.method, r.reference,
                               ["kinematic_viscosity"], confidence=r.confidence,
                               std=None if r.uncertainty is None else r.uncertainty.std, t=t,
                               notes=tuple(i.message for i in r.issues)))
    elif not kin and ctx.is_petroleum_fraction():  # Abbott (1971), distillates only
        from apb.distillation.cuts import _abbott_viscosity
        sg, bp, kw = ctx.value("specific_gravity"), ctx.boiling_point(), ctx.value("watson_k")
        if sg is not None and bp is not None:
            kw = kw or pc.watson_k(bp[0], sg)
            ab = _abbott_viscosity(kw, 141.5 / sg - 131.5, bp[0])
            if ab is not None:
                for t_ab, v in ((convert_f(100.0), ab[0]), (convert_f(210.0), ab[1])):
                    out.append(_mk(ctx, "viscosity", "kinematic_viscosity", v, "mm2/s",
                                   "Abbott et al. (1971) from Kw, API",
                                   "Abbott, Kaufmann & Domash (1971) via Riazi (2005)",
                                   ["specific_gravity", "watson_k"],
                                   confidence=Confidence.LOW, rel=0.2, t=t_ab,
                                   notes=("distillates only (MeABP <= 538 °C); measure for design",)))
    # dynamic <-> kinematic at the same temperature (density referred with ASTM D1250-80)
    rho15 = ctx.value("density", T15)
    if rho15 is not None and not ctx.is_gas():
        cls = ctx.material.vcf_class
        for pv in ctx.props.all("kinematic_viscosity"):
            tk = pv.conditions.temperature
            if tk is not None and not ctx.has("dynamic_viscosity", tk):
                rho = pc.density_at(rho15, T15, tk, cls)
                out.append(_mk(ctx, "viscosity", "dynamic_viscosity", pv.value * rho / 1000.0, "mPa*s", "μ = ν · ρ(T)",
                               "definition; ρ(T) by ASTM D1250-80", ["kinematic_viscosity", "density"],
                               quality=DataQuality.CALCULATED, confidence=Confidence.HIGH, rel=0.01, t=tk))
        for pv in ctx.props.all("dynamic_viscosity"):
            tk = pv.conditions.temperature
            if tk is not None and not ctx.has("kinematic_viscosity", tk):
                rho = pc.density_at(rho15, T15, tk, cls)
                out.append(_mk(ctx, "viscosity", "kinematic_viscosity", pv.value / rho * 1000.0, "mm2/s",
                               "ν = μ / ρ(T)",
                               "definition; ρ(T) by ASTM D1250-80", ["dynamic_viscosity", "density"],
                               quality=DataQuality.CALCULATED, confidence=Confidence.HIGH, rel=0.01, t=tk))
    return out


def convert_f(t_f: float) -> float:
    return (t_f + 459.67) / 1.8


BUILTIN_ESTIMATORS = [
    Estimator("density_relations", "Density / SG / API relations", ("density", "specific_gravity", "api_gravity"),
              ("density|specific_gravity|api_gravity",), _density_relations, "ASTM D1250-80; API definitions",
              "liquids and solids"),
    Estimator("gas_ideal", "Ideal-gas density and relative density", ("density", "gas_relative_density"),
              ("molecular_weight",), _gas_basic, "ideal gas law; ISO 6976", "gases"),
    Estimator("characterisation", "Petroleum fraction characterisation",
              ("watson_k", "molecular_weight", "critical_temperature", "critical_pressure", "acentric_factor",
               "refractive_index"), ("specific_gravity", "boiling point or distillation curve"), _characterisation,
              "Riazi-Daubert (1987); Kesler-Lee (1976); Watson", "hydrocarbon liquids and fractions"),
    Estimator("heating_values", "Heating values", ("hhv", "lhv"), ("carbon+hydrogen or specific_gravity",),
              _heating_values, "Channiwala-Parikh (2002); Cragoe (1929)", "fuels"),
    Estimator("fuel_quality", "AKI, sensitivity, C/H, cetane index, flash point",
              ("aki", "octane_sensitivity", "carbon_hydrogen_ratio", "cetane_index", "flash_point"),
              ("ron+mon | carbon+hydrogen | density+D86",), _fuel_quality, "definitions; ASTM D4737; Riazi (2005)",
              "fuels"),
    Estimator("viscosity", "Viscosity conversions", ("kinematic_viscosity", "dynamic_viscosity"),
              ("kinematic_viscosity|dynamic_viscosity + density",), _viscosity,
              "ASTM D341; ASTM D1250-80; Abbott (1971)",
              "liquids"),
]


def default_correlations() -> CorrelationRegistry:
    reg = CorrelationRegistry()
    for e in BUILTIN_ESTIMATORS:
        reg.register(e)
    return reg


def estimate_missing(material: Material, correlations: CorrelationRegistry | None = None, *,
                     targets: set[str] | None = None, max_passes: int = 4) -> list[Estimate]:
    """All estimates the registered estimators can make for missing properties (iterates for chained estimates)."""
    corr = correlations or default_correlations()
    props = material.properties.copy()
    ctx = EstimationContext(material, props)
    done: list[Estimate] = []
    seen: set[tuple[str, float | None]] = set()
    for _ in range(max_passes):
        new = []
        for est in corr.all():
            try:
                results = est.fn(ctx)
            except APBError:
                continue
            for r in results:
                key = (r.property_id, None if r.temperature is None else round(r.temperature, 2))
                if key in seen or (targets and r.property_id not in targets) or not math.isfinite(r.value):
                    continue
                seen.add(key)
                new.append(r)
                props.add(to_property_value(r))
        if not new:
            break
        done.extend(new)
    return done


def to_property_value(e: Estimate) -> PropertyValue:
    from apb.core.provenance import Conditions, Source, Uncertainty
    unc = None if e.std is None else Uncertainty(std=e.std, basis="estimator allowance (engineering judgement or "
                                                                   "published accuracy of the method)")
    detail = "; ".join([", ".join(f"{p}={v:.6g} {u}" for p, v, u in e.inputs), *e.notes])[:500] or None
    return PropertyValue(e.property_id, e.value, e.unit, e.quality, e.confidence, unc,
                         Source("correlation", reference=e.reference, method=e.method, detail=detail),
                         Conditions(e.temperature), e.estimator)


def apply_estimates(material: Material, estimates: list[Estimate]) -> int:
    """Add estimates to the material (never replacing existing data). Returns the number added."""
    n = 0
    for e in estimates:
        if e.temperature is None and material.properties.has(e.property_id):
            continue
        if e.temperature is not None and material.properties.best(e.property_id, e.temperature) is not None:
            continue
        material.properties.add(to_property_value(e))
        n += 1
    return n
