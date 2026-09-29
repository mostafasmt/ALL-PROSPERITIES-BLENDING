"""Pure calculation handlers: canonical JSON payload -> JSON result.

Handlers receive fully resolved, self-contained inputs (materials inlined), so
a stored calculation can be re-executed later from its recorded input alone.
This is the basis of the reproducibility guarantee (see ``CalcService.rerun``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from apb.blending.engine import BlendComponent, BlendEngine, BlendOptions, BlendRecipe
from apb.blending.optimizer import OptComponent, OptProblem, optimize_blend
from apb.blending.specs import BUILTIN_SPECS, Specification, SpecLimit, check_specification
from apb.core.errors import NotFoundError, ValidationError
from apb.core.units import convert
from apb.distillation.conversions import tbp_to_d86, to_tbp
from apb.distillation.curves import CurveType, DistillationCurve
from apb.distillation.cuts import CUT_PRESETS, CutSpec, analyze_cuts
from apb.io.serialization import material_from_dict, material_to_dict
from apb.models.material import Material, MaterialCategory, make_value
from apb.properties.registry import PropertyRegistry
from apb.reactions.hds import HDSInput, hydrotreater
from apb.reactions.reactors import RateLaw, ReactionSpec, conversion_reactor, equilibrium_reactor, kinetic_reactor
from apb.reactions.stoichiometry import balance, parse_reaction, reaction_thermo
from apb.refinery.balance import closure, reconcile
from apb.samples import network_from_dict
from apb.thermo.components import ComponentDB
from apb.thermo.eos import CubicEOS
from apb.thermo.flash import pt_flash


@dataclass
class Ctx:
    registry: PropertyRegistry
    engine: BlendEngine
    db: ComponentDB


# ------------------------------------------------------------------------------ helpers
def material(d: dict[str, Any], ctx: Ctx) -> Material:
    m, _ = material_from_dict(d, ctx.registry)
    return m


def recipe_from(d: dict[str, Any], ctx: Ctx, depth: int = 0) -> BlendRecipe:
    if depth > 10:
        raise ValidationError("blend nesting deeper than 10 levels", code="BLEND.DEPTH")
    comps = []
    for c in d["components"]:
        if c.get("recipe") is not None:
            src: Any = recipe_from(c["recipe"], ctx, depth + 1)
        else:
            src = material(c["material"], ctx)
        comps.append(BlendComponent(src, float(c["amount"]), c["unit"]))
    return BlendRecipe(d["id"], d["name"], comps, category=MaterialCategory(d.get("category", "blend")))


def options_from(d: dict[str, Any], ctx: Ctx) -> BlendOptions:
    measured = {}
    for p in d.get("measured", []):
        pv, _ = make_value(ctx.registry, p["property"], p["value"], p.get("unit"), quality=p.get("quality", "measured"),
                           uncertainty=p.get("uncertainty"), uncertainty_unit=p.get("uncertainty_unit"),
                           uncertainty_is_relative=p.get("uncertainty_is_relative", False),
                           temperature=p.get("temperature"), temperature_unit=p.get("temperature_unit", "degC"))
        measured[pv.property_id] = pv
    return BlendOptions(
        properties=d.get("properties"), rule_overrides=dict(d.get("rule_overrides", {})),
        temperatures={k: [t + 273.15 for t in v] for k, v in d.get("temperatures_c", {}).items()},
        missing_data=d.get("missing_data", "range"), uncertainty=d.get("uncertainty", "linear"),
        mc_samples=int(d.get("mc_samples", 2000)), seed=int(d.get("seed", 12345)),
        interaction_coefficients={k: dict(v) for k, v in d.get("interaction_coefficients", {}).items()},
        apply_shrinkage=bool(d.get("apply_shrinkage", False)),
        blend_distillation=bool(d.get("blend_distillation", True)),
        measured=measured, normalize=bool(d.get("normalize", False)), d86_method=d.get("d86_method", "daubert_1994"),
        max_missing_share_for_range=float(d.get("max_missing_share_for_range", 0.5)))


def canonical_spec(spec_id: str | None, spec: dict[str, Any] | None, registry: PropertyRegistry) -> dict | None:
    """Spec in canonical units (limits converted from the entered units)."""
    if spec_id:
        if spec_id not in BUILTIN_SPECS:
            raise NotFoundError(f"unknown specification '{spec_id}'", code="SPEC.UNKNOWN")
        s = BUILTIN_SPECS[spec_id]
        return {"id": s.id, "name": s.name, "source": s.source, "disclaimer": s.disclaimer,
                "limits": [{"property_id": lim.property_id, "min": lim.min, "max": lim.max,
                            "temperature": lim.temperature, "basis": lim.basis, "test_method": lim.test_method,
                            "note": lim.note} for lim in s.limits]}
    if not spec:
        return None
    return {"id": spec["id"], "name": spec["name"], "limits": [limit_to_canonical(lim, registry)
                                                               for lim in spec["limits"]]}


def limit_to_canonical(lim: dict[str, Any], registry: PropertyRegistry) -> dict[str, Any]:
    d = registry.resolve(lim["property_id"])
    unit = lim.get("unit") or d.display_unit or d.canonical_unit

    def conv(v: float | None) -> float | None:
        return None if v is None else d.to_canonical(v, unit)[0]

    basis = d.basis_of_unit(unit) if d.is_composition else None
    t = lim.get("temperature_c")
    return {"property_id": d.id, "min": conv(lim.get("min")), "max": conv(lim.get("max")),
            "temperature": None if t is None else t + 273.15, "basis": basis,
            "test_method": lim.get("test_method", ""), "note": lim.get("note", "")}


def spec_from(d: dict[str, Any]) -> Specification:
    return Specification(d["id"], d["name"], tuple(SpecLimit(lim["property_id"], lim.get("min"), lim.get("max"),
                                                             lim.get("temperature"), lim.get("test_method", ""),
                                                             lim.get("note", ""), lim.get("basis"))
                                                   for lim in d["limits"]), d.get("source", ""))


def curve_from(d: dict[str, Any]) -> DistillationCurve:
    return DistillationCurve.from_points(d["type"], [(float(a), float(b)) for a, b in d["points"]],
                                         unit=d.get("unit", "degC"), basis=d.get("basis"), pressure=d.get("pressure"),
                                         pressure_unit=d.get("pressure_unit", "mmHg"), label=d.get("label", ""))


# ------------------------------------------------------------------------------ handlers
def h_blend(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    res = ctx.engine.blend(recipe_from(p["recipe"], ctx), options_from(p.get("options", {}), ctx))
    out: dict[str, Any] = {"blend": res.to_dict(), "material": material_to_dict(res.material)}
    if p.get("spec"):
        out["spec_report"] = check_specification(res, spec_from(p["spec"]), registry=ctx.registry).to_dict()
    return out


def h_optimize(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    comps = [OptComponent(material(c["material"], ctx), c.get("cost", 0.0), c.get("min_amount", 0.0),
                          c.get("max_amount")) for c in p["components"]]
    limits = [SpecLimit(lim["property_id"], lim.get("min"), lim.get("max"), lim.get("temperature"),
                        lim.get("test_method", ""), lim.get("note", ""), lim.get("basis")) for lim in p["constraints"]]
    res = optimize_blend(OptProblem(comps, limits, p.get("basis", "volume"), p.get("total_amount", 1.0),
                                    p.get("name", "optimised blend")), ctx.engine)
    return res.to_dict()


def h_cuts(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    m = material(p["material"], ctx)
    if p.get("cuts"):
        cuts = [CutSpec.from_celsius(c["name"], c.get("start_c"), c.get("end_c")) for c in p["cuts"]]
    else:
        cuts = [CutSpec.from_celsius(*c) for c in CUT_PRESETS[p.get("preset") or "full_range"]]
    a = analyze_cuts(m, cuts, ctx.engine, step_k=float(p.get("step_k", 5.0)),
                     d86_method=p.get("d86_method", "daubert_1994"))
    out = a.to_dict()
    out["cut_materials"] = [material_to_dict(c.material) for c in a.cuts]
    return out


def h_curve_convert(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    c = curve_from(p["curve"])
    method = p.get("method", "daubert_1994")
    if p.get("target", "TBP") == "TBP":
        out, issues = to_tbp(c, method)
    elif c.curve_type == CurveType.D86:
        out, issues = c, []
    else:
        tbp, i1 = to_tbp(c, method)
        out, i2 = tbp_to_d86(tbp, method)
        issues = i1 + i2
    return {"curve": out.to_dict(), "issues": [i.to_dict() for i in issues]}


def h_curve_interpolate(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    c = curve_from(p["curve"]) if not p.get("reconcile") else None
    issues: list[Any] = []
    if c is None:
        raw = p["curve"]
        pts = sorted((float(a), convert(float(b), raw.get("unit", "degC"), "K")) for a, b in raw["points"])
        from apb.distillation.curves import DEFAULT_BASIS, CurveBasis
        ct = CurveType(raw["type"])
        c0 = DistillationCurve(ct, CurveBasis(raw["basis"]) if raw.get("basis") else DEFAULT_BASIS.get(
            ct, CurveBasis.VOLUME), tuple(p_ for p_, _ in pts), tuple(t for _, t in pts))
        c, issues = c0.reconcile()
    if p.get("smooth"):
        c = c.smoothed()
    fit = c.model.fit
    rows = [{"percent": pc, "temperature_c": c.temperature_at(pc) - 273.15, "extrapolated": c.is_extrapolated(pc),
             "confidence": c.confidence_at(pc).label} for pc in p.get("percents", [])]
    return {"curve": c.to_dict(), "points": rows, "issues": [i.to_dict() for i in issues + c.validate()],
            "riazi_fit": None if fit is None else {"t0_K": fit.t0, "A": fit.a, "B": fit.b, "rms_K": fit.rms}}


def _state(p: dict[str, Any], ctx: Ctx) -> tuple[CubicEOS, list[float], float, float]:
    comps = [ctx.db.get(c) for c in p["components"]]
    if len(p["composition"]) != len(comps):
        raise ValidationError("one composition entry per component is required")
    eos = CubicEOS(comps, p.get("model", "PR"), p.get("kij"))
    t = convert(p["temperature"], p.get("temperature_unit", "degC"), "K")
    pr = convert(p["pressure"], p.get("pressure_unit", "kPa"), "Pa")
    return eos, list(p["composition"]), t, pr


def h_eos(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    eos, z, t, pr = _state(p, ctx)
    roots = eos.z_roots(t, pr, z)
    zs = eos.z(t, pr, z)
    return {"model": eos.p.name, "temperature_K": t, "pressure_Pa": pr, "z_roots": roots, "z_stable": zs,
            "phi": eos.phi(t, pr, z).tolist(), "density_kg_m3": eos.density(t, pr, z),
            "molar_volume_m3_mol": eos.molar_volume(t, pr, z),
            "enthalpy_departure_J_mol": eos.enthalpy_departure(t, pr, z),
            "components": [c.id for c in eos.components],
            "notes": ["cubic-EOS liquid densities are typically 5-15 % in error (no volume translation)"]}


def h_flash(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    eos, z, t, pr = _state(p, ctx)
    r = pt_flash(eos, z, t, pr)
    out = r.to_dict()
    out["components"] = [c.id for c in eos.components]
    out["model"] = eos.p.name
    return out


def h_psat(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    c = ctx.db.get(p["component"])
    t = convert(p["temperature"], p.get("temperature_unit", "degC"), "K")
    eos = CubicEOS([c], p.get("model", "PR"))
    return {"component": c.id, "temperature_K": t, "psat_Pa": eos.psat(t), "model": eos.p.name}


def h_reaction_parse(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    r = parse_reaction(p["equation"], ctx.db)
    th = reaction_thermo(r, ctx.db)
    temps = p.get("temperatures_k", [298.15])
    return {"reaction": r.to_dict(), "thermo": th.to_dict(),
            "thermo_at": [th.to_dict(t) for t in temps] if th.complete and r.is_balanced() else []}


def h_reaction_balance(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    r = balance(p["reactants"], p["products"], ctx.db, reversible=p.get("reversible", False))
    return {"reaction": r.to_dict(), "thermo": reaction_thermo(r, ctx.db).to_dict(298.15)}


def h_conversion(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    specs = [ReactionSpec(parse_reaction(s["equation"], ctx.db), s.get("conversion"), s.get("key_species"),
                          s.get("extent")) for s in p["reactions"]]
    return conversion_reactor(dict(p["inlet"]), specs, mode=p.get("mode", "sequential"), t_in=p.get("t_in_k"),
                              t_out=p.get("t_out_k"), db=ctx.db).to_dict()


def h_equilibrium(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    rx = [parse_reaction(e, ctx.db) for e in p["equations"]]
    return equilibrium_reactor(dict(p["inlet"]), rx, p["temperature_k"], p["pressure_kpa"] * 1000.0, db=ctx.db,
                               k_override=p.get("k_override")).to_dict()


def h_kinetic(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    laws = [RateLaw(parse_reaction(law["equation"], ctx.db), law["k0"], law["ea_kj_mol"] * 1000.0, law.get("orders"),
                    law.get("reversible", False)) for law in p["laws"]]
    return kinetic_reactor(dict(p["inlet"]), laws, reactor=p.get("reactor", "pfr"), t=p["temperature_k"],
                           p=p.get("pressure_kpa", 101.325) * 1000.0, volume=p["volume_m3"],
                           phase=p.get("phase", "gas"), volumetric_flow=p.get("volumetric_flow_m3_h"),
                           residence_time=p.get("residence_time_h"), deactivation=p.get("deactivation"),
                           kd=p.get("kd", 0.0), time_on_stream=p.get("time_on_stream_h", 0.0), db=ctx.db).to_dict()


def h_hds(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    inp = HDSInput(
        feed_mass_flow=p["feed_mass_flow"], feed_sulfur_wt=p["feed_sulfur_wt"], feed_density=p["feed_density"],
        lhsv=p["lhsv"], temperature=p["temperature_c"] + 273.15, k0=p["k0"], ea=p["ea_kj_mol"] * 1000.0,
        order=p.get("order", 1.0), activity=p.get("activity", 1.0),
        h2_partial_pressure=p.get("h2_partial_pressure_bar"), h2_order=p.get("h2_order", 0.0),
        feed_nitrogen_wt=p.get("feed_nitrogen_wt", 0.0), k0_hdn=p.get("k0_hdn"),
        ea_hdn=None if p.get("ea_hdn_kj_mol") is None else p["ea_hdn_kj_mol"] * 1000.0,
        h2_per_s=p.get("h2_per_s", 2.0), h2_per_n=p.get("h2_per_n", 3.0),
        olefin_saturation_h2=p.get("olefin_saturation_h2", 0.0),
        aromatic_saturation_h2=p.get("aromatic_saturation_h2", 0.0),
        heat_per_mol_h2=None if p.get("heat_kj_per_mol_h2") is None else p["heat_kj_per_mol_h2"] * 1000.0)
    return hydrotreater(inp).to_dict()


def h_balance(p: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    net = network_from_dict(p["network"])
    out: dict[str, Any] = {"closure": closure(net, tolerance_pct=p.get("tolerance_pct", 0.5)).to_dict()}
    if p.get("reconcile", True):
        out["reconciliation"] = reconcile(net, default_rel_std=p.get("default_rel_std", 0.01),
                                          alpha=p.get("alpha", 0.05)).to_dict()
    return out


HANDLERS: dict[str, Callable[[dict[str, Any], Ctx], dict[str, Any]]] = {
    "blend": h_blend, "optimize": h_optimize, "cuts": h_cuts,
    "distillation.convert": h_curve_convert, "distillation.interpolate": h_curve_interpolate,
    "thermo.eos": h_eos, "thermo.flash": h_flash, "thermo.psat": h_psat,
    "reaction.parse": h_reaction_parse, "reaction.balance": h_reaction_balance,
    "reaction.conversion": h_conversion, "reaction.equilibrium": h_equilibrium, "reaction.kinetic": h_kinetic,
    "reaction.hds": h_hds, "balance": h_balance,
}
