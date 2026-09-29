"""Property blending engine.

For every property the engine selects the property's blending rule (or a
user-selected alternative), gathers component values at consistent conditions,
converts recipe amounts to the rule's basis, blends, propagates uncertainty,
grades confidence, and records a full calculation trace. Nothing is silently
averaged:

* properties without a reliable mixing rule are reported ``not_blendable``;
* missing component data give a *range* (component unknown at its plausible
  bounds) or ``missing`` - never a renormalised value;
* derived properties (API, AKI, C/H, cetane index, D86 points, ...) are
  recomputed from blended primitives, not averaged;
* measured values for the blend override calculations, and disagreement
  beyond the combined uncertainty is flagged.

Blends may contain other blends (recursive / multi-stage blending). Each
result carries the traces of its sub-blends, so any number can be followed
back to the original component data.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from apb import ENGINE_VERSION
from apb.blending.basis import T15, FractionSet, augment, compute_fractions
from apb.blending.rules import BlendRule, RuleKind, RuleRegistry, blend_with_interactions
from apb.core.errors import APBError, Issue, Severity, ValidationError, error, info, warning
from apb.core.provenance import (
    CalculationTrace,
    Conditions,
    Confidence,
    DataQuality,
    PropertyValue,
    Source,
    TraceInput,
    Uncertainty,
    derived_quality,
    weakest_quality,
)
from apb.core.validation import check_property_consistency, check_property_value
from apb.correlations import petroleum as pc
from apb.distillation.blending import blend_curves
from apb.distillation.curves import CURVE_PREFERENCE, CurveBasis, CurveType, DistillationCurve
from apb.models.material import Material, MaterialCategory, Phase, PropertySet, StreamRole
from apb.properties.catalog import default_registry
from apb.properties.registry import PropertyDefinition, PropertyRegistry
from apb.uncertainty import propagation

_T_ROUND = 2  # decimals (K) when grouping temperatures
M_AIR = 28.9647  # g/mol, dry air (ISO 6976)
D86_MAX_TBP95 = 693.15  # K: ASTM D86 is not applicable to materials boiling much above ~400 °C
_EXACT_RULES = {"linear_mass", "linear_volume", "linear_mole", "linear_composition", "molar_mass",
                "carbon_weighted"}
_D86_POINTS = {"d86_ibp": 0.0, "d86_t10": 10.0, "d86_t50": 50.0, "d86_t90": 90.0, "d86_t95": 95.0,
               "d86_fbp": 100.0}
_EVAP = {"e70": 70.0, "e100": 100.0, "e150": 150.0, "e250": 250.0, "e350": 350.0}
_DERIVED_ORDER = ["api_gravity", "aki", "octane_sensitivity", "carbon_hydrogen_ratio",
                  "hydrogen_carbon_atomic_ratio", "hhv_volumetric", "wobbe_index", *list(_D86_POINTS), *list(_EVAP),
                  "cetane_index", "watson_k", "dynamic_viscosity"]


# ============================================================================ inputs / outputs
@dataclass
class BlendComponent:
    material: Material | BlendRecipe
    amount: float
    unit: str


@dataclass
class BlendOptions:
    properties: list[str] | None = None  # None -> every property available in any component
    rule_overrides: dict[str, str] = field(default_factory=dict)
    temperatures: dict[str, list[float]] = field(default_factory=dict)  # K, for temperature-dependent props
    missing_data: str = "range"  # "range" | "skip"
    uncertainty: str = "linear"  # "none" | "linear" | "monte_carlo"
    mc_samples: int = 2000
    seed: int = 12345
    interaction_coefficients: dict[str, dict[str, float]] = field(default_factory=dict)  # pid -> {"a|b": I}
    apply_shrinkage: bool = False
    blend_distillation: bool = True
    measured: dict[str, PropertyValue] = field(default_factory=dict)
    normalize: bool = False
    d86_method: str = "daubert_1994"
    max_depth: int = 10
    max_missing_share_for_range: float = 0.5  # beyond this share a range is uninformative -> "missing"


@dataclass
class BlendRecipe:
    id: str
    name: str
    components: list[BlendComponent]
    options: BlendOptions | None = None
    category: MaterialCategory = MaterialCategory.BLEND
    stream_role: StreamRole = StreamRole.UNSPECIFIED
    description: str = ""


@dataclass
class PropertyResult:
    property_id: str
    name: str
    unit: str
    value: float | None
    status: str  # calculated | measured | range | missing | not_blendable | error
    rule_id: str
    rule_name: str
    temperature: float | None = None
    basis: str | None = None
    reference: str = ""
    equation: str = ""
    quality: DataQuality = DataQuality.CALCULATED
    confidence: Confidence = Confidence.MEDIUM
    uncertainty: Uncertainty | None = None
    low: float | None = None
    high: float | None = None
    assumptions: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    missing_components: list[str] = field(default_factory=list)
    calculated_value: float | None = None
    trace: CalculationTrace | None = None

    @property
    def key(self) -> str:
        return self.property_id if self.temperature is None else f"{self.property_id}@{self.temperature:.2f}K"

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key, "property_id": self.property_id, "name": self.name, "unit": self.unit,
            "value": self.value, "status": self.status, "rule_id": self.rule_id, "rule_name": self.rule_name,
            "temperature": self.temperature, "basis": self.basis, "reference": self.reference,
            "equation": self.equation, "quality": self.quality.value, "confidence": self.confidence.label,
            "uncertainty": None if self.uncertainty is None else self.uncertainty.to_dict(),
            "low": self.low, "high": self.high, "assumptions": list(self.assumptions),
            "issues": [i.to_dict() for i in self.issues], "missing_components": list(self.missing_components),
            "calculated_value": self.calculated_value,
            "trace": None if self.trace is None else self.trace.to_dict(),
        }


@dataclass
class BlendResult:
    id: str
    name: str
    fractions: FractionSet
    properties: list[PropertyResult]
    material: Material
    tbp: DistillationCurve | None = None
    d86: DistillationCurve | None = None
    issues: list[Issue] = field(default_factory=list)
    compatibility: dict[str, Any] | None = None
    children: list[BlendResult] = field(default_factory=list)
    engine_version: str = ENGINE_VERSION

    def get(self, property_id: str, temperature: float | None = None) -> PropertyResult | None:
        for r in self.properties:
            if r.property_id == property_id and (temperature is None or (
                    r.temperature is not None and abs(r.temperature - temperature) < 0.05)):
                return r
        return None

    def value(self, property_id: str, temperature: float | None = None) -> float | None:
        r = self.get(property_id, temperature)
        return None if r is None else r.value

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "engine_version": self.engine_version,
            "fractions": self.fractions.to_dict(),
            "properties": [p.to_dict() for p in self.properties],
            "tbp": None if self.tbp is None else self.tbp.to_dict(),
            "d86": None if self.d86 is None else self.d86.to_dict(),
            "issues": [i.to_dict() for i in self.issues],
            "compatibility": self.compatibility,
            "children": [c.to_dict() for c in self.children],
        }


# ============================================================================ engine
class BlendEngine:
    """Stateless blending service (inject custom registries for extensions/plugins)."""

    def __init__(self, registry: PropertyRegistry | None = None, rules: RuleRegistry | None = None) -> None:
        self.registry = registry or default_registry()
        self.rules = rules or RuleRegistry()

    # ------------------------------------------------------------------ public API
    def blend(self, recipe: BlendRecipe | list[BlendComponent], options: BlendOptions | None = None,
              *, _stack: tuple[str, ...] = ()) -> BlendResult:
        if isinstance(recipe, list):
            recipe = BlendRecipe("blend", "Blend", recipe)
        opts = options or recipe.options or BlendOptions()
        if len(_stack) >= opts.max_depth:
            raise ValidationError(f"blend nesting deeper than {opts.max_depth} levels", code="BLEND.DEPTH")
        if recipe.id in _stack:
            raise ValidationError(f"circular blend definition: {' -> '.join((*_stack, recipe.id))}",
                                  code="BLEND.CYCLE")
        issues: list[Issue] = []
        materials: list[Material] = []
        children: list[BlendResult] = []
        for comp in recipe.components:
            if isinstance(comp.material, BlendRecipe):
                child = self.blend(comp.material, comp.material.options or opts, _stack=(*_stack, recipe.id))
                children.append(child)
                materials.append(child.material)
            else:
                materials.append(comp.material)
        props: list[PropertySet] = []
        for m in materials:
            p, iss = augment(m)
            props.append(p)
            issues.extend(iss)
        fractions = compute_fractions(materials, props, [c.amount for c in recipe.components],
                                      [c.unit for c in recipe.components], normalize=opts.normalize)
        issues.extend(fractions.issues)
        ctx = _Ctx(self, materials, props, fractions, opts)

        # ---- distillation
        tbp = d86 = None
        curves = [self._component_curve(m) for m in materials]
        if opts.blend_distillation and any(c is not None for c in curves):
            if all(c is not None for c in curves):
                try:
                    tbp, d86, iss = blend_curves(curves, fractions.volume, fractions.mass,  # type: ignore[arg-type]
                                                 d86_method=opts.d86_method, d86_max_tbp95=D86_MAX_TBP95)
                    issues.extend(iss)
                except APBError as exc:
                    issues.append(exc.to_issue())
                if (d86 is None and tbp is not None and tbp.basis == CurveBasis.VOLUME
                        and tbp.temperature_at(95.0) > D86_MAX_TBP95):
                    issues.append(info("BLEND.D86_NOT_APPLICABLE",
                                       "blend boils above ~400 °C: ASTM D86 (and D86-derived properties) not "
                                       "applicable; the TBP curve is reported instead"))
                    d86 = None
            else:
                missing = [m.name for m, c in zip(materials, curves, strict=True) if c is None]
                issues.append(warning("BLEND.DISTILLATION_INCOMPLETE",
                                      f"no distillation data for {', '.join(missing)}: blend curve not computed"))
        ctx.tbp, ctx.d86 = tbp, d86

        # ---- base properties
        base_ids, derived_ids = self._property_scope(props, opts)
        for pid in base_ids:
            defn = self.registry.get(pid)
            for t in self._temperatures(defn, props, opts):
                ctx.results.append(self._blend_one(ctx, defn, t))
        # ---- derived properties
        for pid in _DERIVED_ORDER:
            if pid in derived_ids:
                ctx.results.extend(self._derive(ctx, pid))
        for pid in opts.properties or []:
            if pid in self.registry and not any(r.property_id == pid for r in ctx.results):
                defn = self.registry.get(pid)
                miss = PropertyResult(pid, defn.name, defn.canonical_unit, None, "missing", defn.default_rule,
                                      self.rules.get(defn.default_rule).name, confidence=Confidence.UNRELIABLE)
                miss.issues.append(warning("BLEND.NO_DATA", f"{defn.name}: no component data (or derivation "
                                                            "inputs) available", property=pid))
                ctx.results.append(miss)
        # ---- measured overrides
        for pid, measured in opts.measured.items():
            self._apply_measurement(ctx, pid, measured)
        # ---- shrinkage
        if opts.apply_shrinkage:
            self._shrinkage(ctx)
        # ---- whole-blend checks
        values = {r.property_id: r.value for r in ctx.results if r.value is not None and r.temperature is None}
        for r in ctx.results:
            if r.property_id == "density" and r.value is not None:
                values["density"] = r.value
        issues.extend(check_property_consistency(values))
        issues.extend(ctx.extra_issues)
        compatibility = self._compatibility(ctx)
        if compatibility and compatibility.get("compatible") is False:
            issues.append(error("BLEND.INCOMPATIBLE", compatibility["message"]))

        material = self._to_material(recipe, ctx, tbp, d86, children)
        return BlendResult(recipe.id, recipe.name, fractions, ctx.results, material, tbp, d86, issues,
                           compatibility, children)

    # ------------------------------------------------------------------ scope
    def _property_scope(self, props: list[PropertySet], opts: BlendOptions) -> tuple[list[str], set[str]]:
        available: set[str] = set()
        for p in props:
            available.update(p.ids())
        base: list[str] = []
        derived: set[str] = set()
        requested = opts.properties
        deps = _dependencies(requested) if requested is not None else set()
        for defn in self.registry:
            pid = defn.id
            rule_id = opts.rule_overrides.get(pid, defn.default_rule)
            kind = self.rules.get(rule_id).kind
            if kind in (RuleKind.DERIVED, RuleKind.DISTILLATION) or pid in _SPECIAL_DERIVED:
                if requested is None or pid in requested:
                    derived.add(pid)
                continue
            if pid in available and (requested is None or pid in requested or pid in deps):
                base.append(pid)
        return base, derived

    def _temperatures(self, defn: PropertyDefinition, props: list[PropertySet], opts: BlendOptions
                      ) -> list[float | None]:
        if defn.id == "density":
            return [T15]
        if not defn.temperature_dependent:
            return [None]
        if defn.id in opts.temperatures:
            return list(opts.temperatures[defn.id])
        temps: set[float] = set()
        for p in props:
            temps.update(round(t, _T_ROUND) for t in p.temperatures(defn.id))
        return sorted(temps) or [None]

    @staticmethod
    def _component_curve(m: Material) -> DistillationCurve | None:
        c = m.curve(*CURVE_PREFERENCE)
        if c is not None:
            return c
        pts = [(pct, m.value(pid)) for pid, pct in _D86_POINTS.items() if m.value(pid) is not None]
        if len(pts) >= 3:
            pts.sort()
            temps = [t for _, t in pts]
            if all(b > a for a, b in zip(temps, temps[1:], strict=False)):
                return DistillationCurve(CurveType.D86, CurveBasis.VOLUME, tuple(p for p, _ in pts),
                                         tuple(temps), None, DataQuality.MEASURED,
                                         Source("calculation", detail="assembled from scalar D86 points"), m.name)
        return None

    # ------------------------------------------------------------------ one property
    def _component_value(self, ctx: _Ctx, i: int, defn: PropertyDefinition, t: float | None
                         ) -> tuple[PropertyValue | None, Issue | None]:
        props = ctx.props[i]
        if t is None:
            return props.best(defn.id), None
        exact = props.best(defn.id, t)
        if exact is not None:
            return exact, None
        if defn.id == "kinematic_viscosity":
            temps = props.temperatures(defn.id)
            if len(temps) >= 2:
                pts = [(tt, props.value(defn.id, tt)) for tt in temps]
                res = pc.viscosity_at_temperature(pts, t)  # type: ignore[arg-type]
                q = weakest_quality([props.best(defn.id, tt).quality for tt in temps] + [res.quality])  # type: ignore
                pv = PropertyValue(defn.id, res.value, defn.canonical_unit, q, res.confidence, res.uncertainty,
                                   Source("calculation", reference=res.reference, method=res.method),
                                   Conditions(t), res.method, issues=res.issues,
                                   trace=CalculationTrace(res.method, "ASTM D341 viscosity-temperature",
                                                          res.reference, "log log Z = A - B log T",
                                                          [TraceInput(f"ν@{tt - 273.15:g}°C", v, "mm2/s")
                                                           for tt, v in pts]))
                return pv, info("BLEND.D341_CONVERTED",
                                f"{ctx.materials[i].name}: viscosity at {t - 273.15:g} °C from ASTM D341 using "
                                f"{', '.join(f'{tt - 273.15:g}' for tt in temps)} °C data",
                                material=ctx.materials[i].id)
            if temps:
                return None, warning("BLEND.VISCOSITY_TEMPERATURE",
                                     f"{ctx.materials[i].name}: viscosity known only at "
                                     f"{temps[0] - 273.15:g} °C; a second temperature is needed to convert "
                                     f"to {t - 273.15:g} °C (ASTM D341)", material=ctx.materials[i].id)
        return None, None

    def _blend_one(self, ctx: _Ctx, defn: PropertyDefinition, t: float | None,
                   rule_id: str | None = None) -> PropertyResult:
        rule = self.rules.get(rule_id or ctx.opts.rule_overrides.get(defn.id, defn.default_rule))
        conf_cap = Confidence.HIGH
        res = PropertyResult(defn.id, defn.name, defn.canonical_unit, None, "calculated", rule.id, rule.name, t,
                             reference=rule.reference, equation=rule.equation)
        res.assumptions.extend(defn.blend_notes)
        res.assumptions.extend(rule.assumptions)
        n = len(ctx.materials)
        pvs: list[PropertyValue | None] = []
        for i in range(n):
            pv, iss = self._component_value(ctx, i, defn, t)
            pvs.append(pv)
            if iss is not None:
                res.issues.append(iss)
        inputs = [TraceInput(ctx.materials[i].name, None if pv is None else pv.value,
                             None if pv is None else pv.unit, None if pv is None else pv.quality,
                             ctx.materials[i].id, defn.id) for i, pv in enumerate(pvs)]
        res.trace = CalculationTrace(rule.id, rule.name, rule.reference, rule.equation, inputs,
                                     children=[pv.trace for pv in pvs if pv is not None and pv.trace is not None])

        scope_problem = _phase_scope_problem(defn.phase_scope, ctx.materials)
        if scope_problem is not None:
            res.status, res.confidence, res.quality = "not_blendable", Confidence.UNRELIABLE, DataQuality.ESTIMATED
            res.issues.append(warning("BLEND.PHASE_NOT_APPLICABLE", f"{defn.name}: {scope_problem}",
                                      property=defn.id, phase_scope=defn.phase_scope))
            return res
        if rule.kind == RuleKind.NOT_BLENDABLE:
            res.status, res.confidence, res.quality = "not_blendable", Confidence.UNRELIABLE, DataQuality.ESTIMATED
            res.issues.append(warning("BLEND.NOT_BLENDABLE",
                                      f"{defn.name}: no reliable mixing rule - measure the blend "
                                      "(or use a thermodynamic model where applicable)", property=defn.id))
            if defn.safety_critical:
                lows = [pv.value for pv in pvs if pv is not None]
                if lows:
                    res.issues.append(warning("BLEND.SAFETY_GUIDANCE",
                                              f"lowest component value is {min(lows):g} {defn.canonical_unit}; "
                                              "treat the blend as no better than this until measured",
                                              property=defn.id))
            return res

        # ---- basis
        basis = rule.basis.value if rule.basis is not None else None
        if rule.id == "linear_composition":
            bases = {defn.basis_of_unit(pv.unit) for pv in pvs if pv is not None}
            if len(bases) > 1:
                return _fail(res, "BLEND.MIXED_BASIS",
                             f"{defn.name} reported on different bases ({', '.join(sorted(b or '?' for b in bases))});"
                             " convert to one basis (requires species data)")
            basis = bases.pop() if bases else "mass"
            res.unit = {"mass": "wt%", "volume": "vol%", "mole": "mol%"}[basis]
        res.basis = basis
        frac = ctx.fractions.get(basis) if basis else None
        if frac is None:
            return _fail(res, "BLEND.BASIS_UNAVAILABLE",
                         f"{defn.name} blends on a {basis} basis but {basis} fractions are unavailable "
                         f"({'density' if basis == 'volume' else 'molecular weight'} missing for some components)")
        weights = np.array(frac, dtype=float)
        if rule.id == "carbon_weighted":
            carbon = [ctx.props[i].value("carbon") for i in range(n)]
            if any(c is None for c in carbon):
                rule = self.rules.get("linear_mass")
                res.rule_id, res.rule_name = rule.id, rule.name
                res.issues.append(warning("BLEND.CARBON_MISSING", "carbon content missing: aromaticity blended "
                                                                   "by mass instead of carbon mass"))
                conf_cap = Confidence.MEDIUM
            else:
                weights = weights * np.array(carbon, dtype=float)
                weights = weights / weights.sum()

        missing_idx = [i for i, pv in enumerate(pvs) if pv is None]
        res.missing_components = [ctx.materials[i].name for i in missing_idx]
        known_idx = [i for i in range(n) if i not in missing_idx]
        for i in known_idx:
            v = pvs[i].value  # type: ignore[union-attr]
            if not rule.in_domain(v):
                return _fail(res, "BLEND.RULE_DOMAIN",
                             f"{ctx.materials[i].name}: {defn.name} = {v:g} {defn.canonical_unit} is outside the "
                             f"domain of '{rule.name}'"
                             + (" (try 'chevron_viscosity')" if rule.id == "refutas" else ""))

        blend_fn = self._blend_function(ctx, defn, rule, weights)

        # ---- missing data
        if missing_idx:
            share = float(sum(weights[i] for i in missing_idx))
            msg = (f"{defn.name} missing for {', '.join(res.missing_components)} "
                   f"({share * 100:.3g} % of the blend on a {basis} basis)")
            if share > ctx.opts.max_missing_share_for_range:
                res.status, res.confidence = "missing", Confidence.UNRELIABLE
                res.issues.append(warning("BLEND.MISSING_DATA", msg + "; too much of the blend lacks data for a "
                                          "meaningful range - not calculated", property=defn.id))
                return res
            if ctx.opts.missing_data == "range" and defn.typical_min is not None and defn.typical_max is not None:
                lo_b, hi_b = defn.typical_min, defn.typical_max
                if rule.domain_min is not None and lo_b <= rule.domain_min:
                    lo_b = rule.domain_min + max(1e-6, abs(rule.domain_min) * 1e-3)
                vals_lo = np.array([pvs[i].value if pvs[i] else lo_b for i in range(n)], dtype=float)  # type: ignore
                vals_hi = np.array([pvs[i].value if pvs[i] else hi_b for i in range(n)], dtype=float)  # type: ignore
                try:
                    a, b = blend_fn(vals_lo), blend_fn(vals_hi)
                except (APBError, ValueError, OverflowError, ZeroDivisionError):
                    return _fail(res, "BLEND.RANGE_FAILED", msg + "; range could not be evaluated")
                res.status, res.low, res.high = "range", min(a, b), max(a, b)
                res.quality, res.confidence = DataQuality.ESTIMATED, Confidence.LOW
                res.issues.append(warning("BLEND.MISSING_DATA", msg + f"; result is a range assuming the missing "
                                          f"values lie within the plausible range [{defn.typical_min:g}, "
                                          f"{defn.typical_max:g}] {defn.canonical_unit}. Measure the missing "
                                          "components to obtain a single value.", property=defn.id))
                return res
            res.status, res.confidence = "missing", Confidence.UNRELIABLE
            res.issues.append(warning("BLEND.MISSING_DATA", msg + "; not calculated", property=defn.id))
            return res

        x = np.array([pv.value for pv in pvs], dtype=float)  # type: ignore[union-attr]
        try:
            value = blend_fn(x)
        except (APBError, ValueError, OverflowError, ZeroDivisionError) as exc:
            return _fail(res, "BLEND.CALCULATION_FAILED", f"{defn.name}: {exc}")
        res.value = float(value)
        res.trace.parameters = {"basis": basis, "fractions": [float(w) for w in weights],
                                "temperature_K": t}
        if rule.kind == RuleKind.INDEX:
            res.trace.intermediates = {"component_indices": [rule.index(float(v)) for v in x],
                                       "blend_index": rule.index(res.value)}

        # ---- quality & confidence
        exact = rule.id in _EXACT_RULES and defn.blend_confidence == Confidence.HIGH
        res.quality = derived_quality([pv.quality for pv in pvs],  # type: ignore[union-attr]
                                      DataQuality.CALCULATED if exact else DataQuality.CORRELATED)
        conf = defn.blend_confidence if rule.id == defn.default_rule else self._alt_confidence(defn, rule)
        res.confidence = min([conf, conf_cap] + [pv.confidence for pv in pvs])  # type: ignore[union-attr]
        if rule.id == "interaction_volume" and not ctx.opts.interaction_coefficients.get(defn.id):
            res.issues.append(warning("BLEND.NO_INTERACTIONS", "no interaction coefficients supplied: "
                                                               "result equals linear volume blending"))

        # ---- uncertainty
        self._uncertainty(ctx, res, defn, rule, pvs, blend_fn, x)
        if rule.id != defn.default_rule:
            res.issues.append(info("BLEND.ALTERNATIVE_RULE", f"{defn.name}: alternative rule '{rule.name}' used "
                                                            f"instead of default '{defn.default_rule}'"))
        # ---- physical check
        res.issues.extend(check_property_value(defn, res.value))
        return res

    def _alt_confidence(self, defn: PropertyDefinition, rule: BlendRule) -> Confidence:
        default_kind = self.rules.get(defn.default_rule).kind
        if rule.kind == RuleKind.LINEAR and default_kind != RuleKind.LINEAR:
            return Confidence.LOW
        return min(defn.blend_confidence, rule.default_confidence) if rule.id != "interaction_volume" \
            else Confidence.MEDIUM

    def _blend_function(self, ctx: _Ctx, defn: PropertyDefinition, rule: BlendRule, weights: np.ndarray
                        ) -> Callable[[np.ndarray], float]:
        if rule.id == "interaction_volume":
            coeffs = ctx.opts.interaction_coefficients.get(defn.id, {})
            ids = [m.id for m in ctx.materials]
            n = len(ids)
            mat = np.zeros((n, n))
            for key, val in coeffs.items():
                a, _, b = key.partition("|")
                if a in ids and b in ids and a != b:
                    i, j = ids.index(a), ids.index(b)
                    mat[i, j] = mat[j, i] = float(val)
            return lambda x: blend_with_interactions(np.asarray(x), weights, mat)
        if rule.kind == RuleKind.SPECIAL:  # linear_composition / carbon_weighted: linear on prepared weights
            return lambda x: float(np.dot(weights, np.asarray(x)))
        return lambda x: rule.blend(np.asarray(x, dtype=float), weights)

    def _uncertainty(self, ctx: _Ctx, res: PropertyResult, defn: PropertyDefinition, rule: BlendRule,
                     pvs: list[PropertyValue | None], fn: Callable[[np.ndarray], float], x: np.ndarray) -> None:
        mode = ctx.opts.uncertainty
        mu = defn.method_uncertainty
        method_std = 0.0 if mu is None or res.value is None else mu.std(res.value)
        if rule.id != defn.default_rule and self._alt_confidence(defn, rule) == Confidence.LOW and mu is not None:
            method_std *= 2.0  # an alternative, less suitable rule: double the allowance
        unknown = [ctx.materials[i].name for i, pv in enumerate(pvs)
                   if pv is not None and (pv.uncertainty is None or pv.uncertainty.std is None)]
        u = [0.0 if pv is None or pv.uncertainty is None or pv.uncertainty.std is None else pv.uncertainty.std
             for pv in pvs]
        basis_txt = []
        if mu is not None:
            basis_txt.append(f"method: {mu.basis}")
        else:
            basis_txt.append("method uncertainty not quantified")
        if unknown:
            basis_txt.append("input uncertainty unknown for " + ", ".join(unknown) + " -> reported value is a "
                             "LOWER BOUND of the true uncertainty")
        if mode == "none":
            return
        if mode == "monte_carlo":
            lo = [defn.hard_min] * len(x)
            hi = [defn.hard_max] * len(x)
            pr = propagation.monte_carlo(fn, x, u, method_std=method_std, n=ctx.opts.mc_samples,
                                         seed=ctx.opts.seed, lower=lo, upper=hi)
            if not math.isfinite(pr.std):
                res.issues.append(warning("UNCERTAINTY.MC_FAILED", "Monte Carlo propagation failed; linear used"))
                pr = propagation.linear(fn, x, u, method_std)
            res.uncertainty = Uncertainty(std=pr.std, low=pr.low, high=pr.high,
                                          basis=f"Monte Carlo ({pr.samples} samples); " + "; ".join(basis_txt),
                                          lower_bound=bool(unknown))
        else:
            pr = propagation.linear(fn, x, u, method_std)
            res.uncertainty = Uncertainty(std=pr.std, basis="linear propagation (GUM); " + "; ".join(basis_txt),
                                          lower_bound=bool(unknown))
        res.trace.intermediates["sensitivities"] = list(pr.sensitivities)  # type: ignore[union-attr]
        res.trace.intermediates["method_std"] = method_std  # type: ignore[union-attr]

    # ------------------------------------------------------------------ derived properties
    def _derive(self, ctx: _Ctx, pid: str) -> list[PropertyResult]:
        out = self._derive_one(ctx, pid)
        if out is None:
            return []
        return out if isinstance(out, list) else [out]

    def _derive_one(self, ctx: _Ctx, pid: str) -> PropertyResult | list[PropertyResult] | None:
        defn = self.registry.get(pid)
        get = ctx.value_result

        def make(value: float, inputs: list[PropertyResult], method: str, equation: str, u: float | None = None,
                 conf: Confidence | None = None, quality: DataQuality | None = None,
                 notes: tuple[str, ...] = ()) -> PropertyResult:
            q = quality or derived_quality([r.quality for r in inputs], DataQuality.CALCULATED)
            c = conf if conf is not None else min([defn.blend_confidence] + [r.confidence for r in inputs])
            unc = None
            if u is not None:
                unc = Uncertainty(std=u, basis="propagated from blended inputs")
            r = PropertyResult(pid, defn.name, defn.canonical_unit, value, "calculated", "derived", method,
                               reference=method, equation=equation, quality=q, confidence=c, uncertainty=unc,
                               assumptions=list(defn.blend_notes) + list(notes))
            r.trace = CalculationTrace("derived:" + pid, method, None, equation,
                                       [TraceInput(i.name, i.value, i.unit, i.quality, None, i.property_id)
                                        for i in inputs], children=[i.trace for i in inputs if i.trace])
            r.issues.extend(check_property_value(defn, value))
            return r

        def ustd(r: PropertyResult) -> float:
            return 0.0 if r.uncertainty is None or r.uncertainty.std is None else r.uncertainty.std

        if pid == "api_gravity":
            sg = get("specific_gravity")
            if sg is None:
                return None
            return make(141.5 / sg.value - 131.5, [sg], "API from blended SG", "API = 141.5/SG - 131.5",
                        141.5 / sg.value**2 * ustd(sg))
        if pid in ("aki", "octane_sensitivity"):
            r, m = get("ron"), get("mon")
            if r is None or m is None:
                return None
            u = math.hypot(ustd(r), ustd(m))
            if pid == "aki":
                return make((r.value + m.value) / 2, [r, m], "(RON+MON)/2", "AKI = (RON + MON)/2", u / 2)
            return make(r.value - m.value, [r, m], "RON - MON", "S = RON - MON", u)
        if pid in ("carbon_hydrogen_ratio", "hydrogen_carbon_atomic_ratio"):
            c, h = get("carbon"), get("hydrogen")
            if c is None or h is None or h.value <= 0 or c.value <= 0:
                return None
            if pid == "carbon_hydrogen_ratio":
                v = c.value / h.value
                u = v * math.hypot(ustd(c) / c.value, ustd(h) / h.value)
                return make(v, [c, h], "C/H from blended C and H", "C/H = C / H (mass)", u)
            v = (h.value / 1.008) / (c.value / 12.011)
            u = v * math.hypot(ustd(c) / c.value, ustd(h) / h.value)
            return make(v, [c, h], "H/C atomic from blended C and H", "H/C = (H/1.008)/(C/12.011)", u)
        if pid == "hhv_volumetric":
            hv, rho = get("hhv"), get("density", T15)
            if hv is None or rho is None:
                return None
            v = hv.value * rho.value
            u = v * math.hypot(ustd(hv) / hv.value, ustd(rho) / rho.value)
            return make(v, [hv, rho], "HHV x density", "HHV_vol = HHV · ρ15", u)
        if pid == "wobbe_index":
            if not all(m.phase == Phase.GAS for m in ctx.materials):
                return None  # defined for fuel gases only
            hv = get("hhv_volumetric")
            sg = get("gas_relative_density")
            if hv is None:
                return None
            if sg is not None:
                v = hv.value / math.sqrt(sg.value)
                u = v * math.hypot(ustd(hv) / hv.value, 0.5 * ustd(sg) / sg.value)
                return make(v, [hv, sg], "Wobbe index", "W = HHV_vol / sqrt(d)", u)
            mw = get("molecular_weight")
            if mw is None:
                return None
            d = mw.value / M_AIR
            v = hv.value / math.sqrt(d)
            u = v * math.hypot(ustd(hv) / hv.value, 0.5 * ustd(mw) / mw.value)
            return make(v, [hv, mw], "Wobbe index (ideal-gas relative density)",
                        f"W = HHV_vol / sqrt(M / {M_AIR})", u,
                        notes=("relative density taken as M/M_air (ideal gas)",))
        if pid in _D86_POINTS:
            if ctx.d86 is None:
                return None
            pct = _D86_POINTS[pid]
            v = ctx.d86.temperature_at(pct)
            conf = Confidence.LOW if pct in (0.0, 100.0) else Confidence.MEDIUM
            conf = min(conf, Confidence.MEDIUM if ctx.d86.quality.rank <= 3 else Confidence.LOW)
            notes: tuple[str, ...] = ("D86 obtained by TBP blending and Daubert (1994) conversion",)
            bound_issue = None
            if pct in (0.0, 100.0):
                ends = self._component_d86_ends(ctx, pct)
                if ends:
                    bound = max(ends) if pct == 100.0 else min(ends)
                    if (pct == 100.0 and v > bound) or (pct == 0.0 and v < bound):
                        bound_issue = info("BLEND.D86_END_BOUNDED",
                                           f"{defn.name}: converted value {v - 273.15:.1f} °C bounded by the "
                                           f"{'highest' if pct == 100 else 'lowest'} component value "
                                           f"{bound - 273.15:.1f} °C (physical limit; end-point conversions are "
                                           "the least reliable part of D86<->TBP correlations)")
                        v = bound
                    notes += ("end point bounded by component end points",)
            r = make(v, [], "blended D86 curve", f"T(D86, {pct:g} vol%)", 3.0 if pct not in (0, 100) else 8.0, conf,
                     weakest_quality([ctx.d86.quality, DataQuality.CORRELATED]), notes)
            if bound_issue is not None:
                r.issues.append(bound_issue)
            r.rule_id = "from_distillation"
            return r
        if pid in _EVAP:
            t = _EVAP[pid] + 273.15
            if ctx.d86 is not None:
                v = ctx.d86.percent_at(t)
                r = make(v, [], "blended D86 curve", f"% evaporated at {_EVAP[pid]:g} °C", 2.0, Confidence.MEDIUM,
                         weakest_quality([ctx.d86.quality, DataQuality.CORRELATED]),
                         ("distillation loss neglected (evaporated taken equal to recovered)",))
                r.rule_id = "from_distillation"
                return r
            return self._fallback_linear(ctx, defn, "linear_volume")
        if pid == "cetane_index":
            rho = get("density", T15)
            pts = [get(k) for k in ("d86_t10", "d86_t50", "d86_t90")]
            if rho is not None and all(p is not None for p in pts):
                cr = pc.cetane_index_result(rho.value, *(p.value - 273.15 for p in pts))  # type: ignore[union-attr]
                if not cr.in_range:
                    ctx.extra_issues.extend(cr.issues)
                    return None
                r = make(cr.value, [rho, *pts], cr.reference, "ASTM D4737 Procedure A (4-variable)",  # type: ignore
                         cr.uncertainty.std if cr.uncertainty else None, cr.confidence, DataQuality.CORRELATED)
                r.issues.extend(cr.issues)
                return r
            return self._fallback_linear(ctx, defn, "linear_volume")
        if pid == "watson_k":
            sg = get("specific_gravity")
            if ctx.tbp is not None and sg is not None:
                try:
                    from apb.distillation.characterization import characterize_curve
                    sm = characterize_curve(ctx.tbp, sg.value, step_k=10.0)
                    kw = pc.watson_k(sm.meabp, sg.value)
                    return make(kw, [sg], "Kw from MeABP of blended TBP", "Kw = MeABP[°R]^(1/3)/SG", 0.1,
                                Confidence.MEDIUM, DataQuality.CORRELATED)
                except APBError:
                    pass
            return self._fallback_linear(ctx, defn, "linear_volume")
        if pid == "dynamic_viscosity":
            rho15 = get("density", T15)
            results: list[PropertyResult] = []
            for kv in [r for r in ctx.results if r.property_id == "kinematic_viscosity" and r.value is not None]:
                if rho15 is None or kv.temperature is None:
                    continue
                rho_t = pc.density_at(rho15.value, T15, kv.temperature, "refined")
                v = kv.value * rho_t / 1000.0  # mm2/s * kg/m3 / 1000 = mPa s
                r = make(v, [kv, rho15], "μ = ν·ρ(T)", "μ = ν · ρ(T), ρ(T) from ρ15 (ASTM D1250-80)",
                         v * math.hypot(ustd(kv) / kv.value, ustd(rho15) / rho15.value), kv.confidence)
                r.temperature = kv.temperature
                results.append(r)
            if results:
                return results
            if any(p.has("dynamic_viscosity") for p in ctx.props):
                return [self._blend_one(ctx, defn, tt) for tt in self._temperatures(defn, ctx.props, ctx.opts)]
            return None
        return None  # pragma: no cover - all derived ids handled above

    def _component_d86_ends(self, ctx: _Ctx, pct: float) -> list[float]:
        """D86 IBP (pct=0) or FBP (pct=100) of every component, or [] if any is unknown."""
        from apb.distillation.conversions import tbp_to_d86, to_tbp

        out = []
        for m in ctx.materials:
            c = self._component_curve(m)
            if c is None:
                return []
            if c.curve_type == CurveType.D86:
                if pct not in c.percents:
                    return []
                out.append(c.temperatures[c.percents.index(pct)])
                continue
            try:
                t, _ = to_tbp(c, ctx.opts.d86_method)
                if t.basis != CurveBasis.VOLUME or t.temperature_at(95.0) > D86_MAX_TBP95:
                    return []
                d, _ = tbp_to_d86(t, ctx.opts.d86_method)
                out.append(d.temperature_at(pct))
            except APBError:  # pragma: no cover - defensive
                return []
        return out

    def _fallback_linear(self, ctx: _Ctx, defn: PropertyDefinition, rule_id: str) -> PropertyResult | None:
        if not all(p.has(defn.id) for p in ctx.props):
            return None
        r = self._blend_one(ctx, defn, None, rule_id)
        r.confidence = min(r.confidence, Confidence.LOW)
        r.issues.append(info("BLEND.FALLBACK_RULE", f"{defn.name}: preferred derivation not possible (distillation "
                                                   f"data missing); scalar values blended with '{rule_id}'"))
        return r

    # ------------------------------------------------------------------ overrides, shrinkage, compatibility
    def _apply_measurement(self, ctx: _Ctx, pid: str, measured: PropertyValue) -> None:
        defn = self.registry.get(pid)
        target = next((r for r in ctx.results if r.property_id == pid and (
            measured.conditions.temperature is None or r.temperature is None
            or abs(r.temperature - measured.conditions.temperature) < 0.05)), None)
        if target is None:
            target = PropertyResult(pid, defn.name, measured.unit, None, "measured", "measured", "Measured on blend")
            ctx.results.append(target)
        calc, calc_u = target.value, target.uncertainty
        target.calculated_value = calc
        target.value, target.status = measured.value, "measured"
        target.quality, target.confidence = measured.quality, measured.confidence
        target.uncertainty = measured.uncertainty
        target.low = target.high = None
        target.issues.append(info("BLEND.MEASURED_OVERRIDE", f"{defn.name}: measured blend value used"
                                  + (f" (calculated {calc:.6g})" if calc is not None else "")))
        if calc is not None:
            u2 = 0.0
            for u in (calc_u, measured.uncertainty):
                if u is not None and u.std is not None:
                    u2 += u.std**2
            dev = measured.value - calc
            if u2 > 0 and abs(dev) > 2.0 * math.sqrt(u2):
                target.issues.append(warning(
                    "BLEND.MEASUREMENT_DEVIATION",
                    f"{defn.name}: measured {measured.value:.6g} deviates from calculated {calc:.6g} by "
                    f"{abs(dev) / math.sqrt(u2):.1f} combined standard uncertainties: check component data, "
                    "or calibrate interaction coefficients", deviation=dev))

    def _shrinkage(self, ctx: _Ctx) -> None:
        rho = ctx.value_result("density", T15)
        if rho is None or len(ctx.materials) != 2 or ctx.fractions.volume is None:
            ctx.extra_issues.append(info("BLEND.SHRINKAGE_SKIPPED", "API MPMS 12.3 shrinkage applies only to "
                                                                    "binary liquid blends with known densities"))
            return
        apis = [p.value("api_gravity") for p in ctx.props]
        if any(a is None for a in apis):
            return
        light = 0 if apis[0] >= apis[1] else 1  # type: ignore[operator]
        c = float(ctx.fractions.volume[light]) * 100.0
        s = pc.shrinkage_api_12_3(c, apis[light], apis[1 - light])  # type: ignore[arg-type]
        new = rho.value / (1.0 - s / 100.0)
        rho.assumptions.append(f"API MPMS 12.3 shrinkage {s:.4f} % applied (ideal ρ {rho.value:.3f} kg/m³)")
        rho.issues.append(info("BLEND.SHRINKAGE", f"volumetric shrinkage {s:.4f} % (API MPMS 12.3)", shrinkage=s))
        rho.calculated_value = rho.value
        rho.value = new
        if ctx.fractions.total_volume is not None:
            ctx.fractions.total_volume *= 1.0 - s / 100.0
            ctx.fractions.assumptions.append(f"total volume reduced by {s:.4f} % shrinkage (API MPMS 12.3)")

    def _compatibility(self, ctx: _Ctx) -> dict[str, Any] | None:
        sbn = [p.value("solubility_blending_number") for p in ctx.props]
        inn = [p.value("insolubility_number") for p in ctx.props]
        if all(v is None for v in sbn):
            return None
        names = [m.name for m in ctx.materials]
        if any(v is None for v in sbn) or ctx.fractions.volume is None:
            return {"model": "Wiehe Oil Compatibility Model", "compatible": None,
                    "message": "S_BN missing for some components or volume fractions unavailable: not evaluated"}
        v = ctx.fractions.volume
        s_mix = float(np.dot(v, np.array(sbn, dtype=float)))
        with_asph = [(names[i], inn[i]) for i in range(len(names)) if inn[i] is not None and inn[i] > 0]
        if not with_asph:
            return {"model": "Wiehe Oil Compatibility Model", "s_bn_mix": s_mix, "compatible": None,
                    "message": "no component with I_N > 0 supplied: compatibility not evaluated"}
        worst_name, i_max = max(with_asph, key=lambda t: t[1])  # type: ignore[arg-type, return-value]
        ok = s_mix > i_max  # type: ignore[operator]
        msg = (f"S_BN(mix) = {s_mix:.1f} {'>' if ok else '<='} I_N,max = {i_max:.1f} ({worst_name}): blend predicted "
               f"{'COMPATIBLE' if ok else 'INCOMPATIBLE - asphaltene precipitation expected'}. Mixing order "
               "matters; the criterion must hold for every intermediate composition.")
        return {"model": "Wiehe Oil Compatibility Model (Wiehe & Kennedy, Energy Fuels 2000, 14, 56)",
                "s_bn_mix": s_mix, "i_n_max": i_max, "limiting_component": worst_name, "compatible": ok,
                "margin": s_mix - i_max, "message": msg}  # type: ignore[operator]

    # ------------------------------------------------------------------ output material
    def _to_material(self, recipe: BlendRecipe, ctx: _Ctx, tbp: DistillationCurve | None,
                     d86: DistillationCurve | None, children: list[BlendResult]) -> Material:
        props = PropertySet()
        for r in ctx.results:
            if r.value is None:
                continue
            try:
                props.add(PropertyValue(r.property_id, r.value, r.unit, r.quality, r.confidence, r.uncertainty,
                                        Source("calculation", method=r.rule_id, detail=f"blend {recipe.id}"),
                                        Conditions(r.temperature), r.rule_name, tuple(r.assumptions),
                                        tuple(r.issues), r.trace))
            except ValueError:  # pragma: no cover - defensive: non-finite values are filtered above
                continue
        curves = [c for c in (tbp, d86) if c is not None]
        phases = {m.phase for m in ctx.materials}
        phase = phases.pop() if len(phases) == 1 else Phase.MULTIPHASE
        trace = CalculationTrace("blend", f"Blend of {len(ctx.materials)} components", None, None,
                                 [TraceInput(m.name, float(w), "mass fraction", None, m.id)
                                  for m, w in zip(ctx.materials, ctx.fractions.mass, strict=True)],  # type: ignore
                                 {"engine_version": ENGINE_VERSION, "amount_class": ctx.fractions.amount_class},
                                 children=[c.material.trace for c in children if c.material.trace])
        return Material(recipe.id, recipe.name, recipe.category, phase, props, distillation=curves,
                        stream_role=recipe.stream_role, description=recipe.description, trace=trace,
                        metadata={"total_mass": ctx.fractions.total_mass,
                                  "total_volume": ctx.fractions.total_volume,
                                  "total_moles": ctx.fractions.total_moles})


# ============================================================================ helpers
@dataclass
class _Ctx:
    engine: BlendEngine
    materials: list[Material]
    props: list[PropertySet]
    fractions: FractionSet
    opts: BlendOptions
    results: list[PropertyResult] = field(default_factory=list)
    tbp: DistillationCurve | None = None
    d86: DistillationCurve | None = None
    extra_issues: list[Issue] = field(default_factory=list)

    def value_result(self, pid: str, temperature: float | None = None) -> PropertyResult | None:
        for r in self.results:
            if r.property_id != pid or r.value is None:
                continue
            if temperature is None or (r.temperature is not None and abs(r.temperature - temperature) < 0.05):
                return r
        return None


_SCOPE_TEXT = {
    "same_phase": "the mixing rule needs all components in the same phase",
    "condensed": "the mixing rule applies to liquids and solids only",
    "liquid": "the mixing rule applies to liquids only",
    "gas": "the mixing rule applies to gas mixtures only",
}


def _phase_scope_problem(scope: str, materials: list[Material]) -> str | None:
    """Why a property's rule does not apply to this set of component phases (None if it does).

    Components of unknown phase are treated as liquids (the default for petroleum materials).
    """
    if scope == "any":
        return None
    phases = [Phase.LIQUID if m.phase == Phase.UNKNOWN else m.phase for m in materials]

    def names(pred: Callable[[Phase], bool]) -> str:
        return ", ".join(m.name for m, p in zip(materials, phases, strict=True) if pred(p))

    offenders = ""
    if scope == "liquid":
        offenders = names(lambda p: p != Phase.LIQUID)
    elif scope == "condensed":
        offenders = names(lambda p: p in (Phase.GAS, Phase.MULTIPHASE))
    elif scope == "gas":
        offenders = names(lambda p: p != Phase.GAS)
    elif scope == "same_phase":
        if Phase.MULTIPHASE in phases:
            offenders = names(lambda p: p == Phase.MULTIPHASE)
        elif len(set(phases)) > 1:
            offenders = ", ".join(f"{m.name} ({p.value})" for m, p in zip(materials, phases, strict=True))
    if not offenders:
        return None
    return f"not applicable to this blend - {_SCOPE_TEXT[scope]} (offending components: {offenders})"


def _fail(res: PropertyResult, code: str, message: str) -> PropertyResult:
    res.status, res.value = "error", None
    res.confidence, res.quality = Confidence.UNRELIABLE, DataQuality.ESTIMATED
    res.issues.append(Issue(code, Severity.ERROR, message, {"property": res.property_id}))
    return res


_SPECIAL_DERIVED = {"dynamic_viscosity", "watson_k", "cetane_index"}

_DEPENDENCIES = {
    "api_gravity": ("specific_gravity",), "aki": ("ron", "mon"), "octane_sensitivity": ("ron", "mon"),
    "carbon_hydrogen_ratio": ("carbon", "hydrogen"), "hydrogen_carbon_atomic_ratio": ("carbon", "hydrogen"),
    "hhv_volumetric": ("hhv", "density"), "cetane_index": ("density", "cetane_index"),
    "wobbe_index": ("hhv", "density", "gas_relative_density", "molecular_weight"),
    "watson_k": ("specific_gravity", "watson_k"), "dynamic_viscosity": ("kinematic_viscosity", "density"),
    "aromaticity": ("carbon",),
}


def _dependencies(requested: list[str]) -> set[str]:
    out: set[str] = set()
    for r in requested:
        out.update(_DEPENDENCIES.get(r, ()))
    return out
