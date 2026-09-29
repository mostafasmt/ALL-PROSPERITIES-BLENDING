"""Minimum-cost blend optimisation with specification constraints.

Formulation
-----------
Decision variables a_i >= 0 are component amounts on the problem basis
(volume, mass or mole). For a property blended by an index rule on basis b,

    g⁻¹( Σ f_i^b g(x_i) ) <= L   <=>   Σ a_i c_i (g(x_i) - g(L)) <= 0     (g increasing)

where c_i converts one unit of amount on the problem basis into basis b
(e.g. volume -> mass: c_i = ρ_i). The constraint is therefore **exactly
linear** for every index rule (Refutas, RVP index, flash/pour/cloud indices,
Lorentz-Lorenz, linear rules, mass/volume/mole weighting). Derived specs
handled exactly: API (-> SG) and AKI (when RON and MON are both linear by
volume).

Properties that are not index-linear (interaction models, distillation
points, cetane index) are not imposed in the LP; they are checked afterwards
with the full blending engine and reported. The LP is solved with HiGHS
(scipy.optimize.linprog). If infeasible, an elastic LP identifies the
minimum relaxation of each constraint needed for feasibility.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.optimize import linprog

from apb.blending.basis import T15, augment
from apb.blending.engine import BlendComponent, BlendEngine, BlendOptions, BlendRecipe, BlendResult
from apb.blending.rules import RuleKind
from apb.blending.specs import Specification, SpecLimit, check_specification
from apb.core.errors import Issue, ValidationError, info, warning
from apb.models.material import Material, PropertySet

_UNITS = {"volume": "m3", "mass": "kg", "mole": "kmol"}


@dataclass
class OptComponent:
    material: Material
    cost: float = 0.0  # per unit amount on the problem basis (e.g. USD/m3)
    min_amount: float = 0.0
    max_amount: float | None = None


@dataclass
class OptProblem:
    components: list[OptComponent]
    constraints: list[SpecLimit]
    basis: str = "volume"  # volume | mass | mole
    total_amount: float = 1.0  # e.g. 1.0 -> fractions; or m3 of product
    name: str = "optimised blend"


@dataclass
class ConstraintReport:
    property_id: str
    kind: str  # "lp" | "post_check"
    limit: str
    lp_value: float | None
    verified_value: float | None
    satisfied: bool | None
    binding: bool = False
    shadow_price: float | None = None
    relaxation_needed: float | None = None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class OptResult:
    status: str  # optimal | infeasible | error
    amounts: dict[str, float]
    fractions: dict[str, float]
    cost: float | None
    constraints: list[ConstraintReport] = field(default_factory=list)
    verification: BlendResult | None = None
    issues: list[Issue] = field(default_factory=list)
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "amounts": self.amounts, "fractions": self.fractions, "cost": self.cost,
                "constraints": [c.to_dict() for c in self.constraints],
                "verification": None if self.verification is None else self.verification.to_dict(),
                "issues": [i.to_dict() for i in self.issues], "message": self.message}


def _conversion(prop: PropertySet, from_b: str, to_b: str) -> float | None:
    """Amount of basis ``to_b`` per unit amount of basis ``from_b`` (kg per m3, kmol per kg, ...)."""
    if from_b == to_b:
        return 1.0
    rho = prop.value("density", T15)
    mw = prop.value("molecular_weight")
    to_mass = {"mass": 1.0, "volume": rho, "mole": mw}[from_b]  # kg per unit
    if to_mass is None:
        return None
    per_kg = {"mass": 1.0, "volume": None if rho is None else 1.0 / rho,
              "mole": None if mw is None else 1.0 / mw}[to_b]
    return None if per_kg is None else to_mass * per_kg


def optimize_blend(problem: OptProblem, engine: BlendEngine | None = None) -> OptResult:
    engine = engine or BlendEngine()
    if problem.basis not in _UNITS:
        raise ValidationError(f"basis must be one of {list(_UNITS)}")
    if problem.total_amount <= 0:
        raise ValidationError("total amount must be positive")
    comps = problem.components
    n = len(comps)
    if n == 0:
        raise ValidationError("no components")
    props = [augment(c.material)[0] for c in comps]
    issues: list[Issue] = []
    ub = [c.max_amount for c in comps]
    lb = [c.min_amount for c in comps]
    a_ub: list[list[float]] = []
    b_ub: list[float] = []
    rows: list[tuple[int, ConstraintReport, str]] = []  # (row index, report, side)
    reports: list[ConstraintReport] = []
    reg = engine.registry

    for lim in problem.constraints:
        d = reg.get(lim.property_id)
        rule_prop, transform = lim.property_id, None
        if lim.property_id == "api_gravity":  # API >= L  <=>  SG <= 141.5/(L+131.5)
            rule_prop = "specific_gravity"
            transform = "api"
        rule = engine.rules.get(reg.get(rule_prop).default_rule)
        linear_combo = lim.property_id == "aki" and all(reg.get(p).default_rule == "linear_volume"
                                                        for p in ("ron", "mon"))
        if not linear_combo and rule.kind not in (RuleKind.LINEAR, RuleKind.INDEX) \
                and rule.id not in ("linear_composition",):
            reports.append(ConstraintReport(lim.property_id, "post_check", _limit_text(lim, d.canonical_unit), None,
                                            None, None, note=f"rule '{rule.id}' is not index-linear: verified after "
                                                             "optimisation only"))
            continue
        unit_txt = {"mass": "wt%", "volume": "vol%", "mole": "mol%"}.get(lim.basis or "", d.canonical_unit)
        report = ConstraintReport(lim.property_id, "lp", _limit_text(lim, unit_txt), None, None, None)
        # component index values and basis conversion
        coef = np.zeros(n)
        idx_vals = []
        basis = rule.basis.value if rule.basis is not None else "volume"
        for i, p in enumerate(props):
            if linear_combo:
                r, m = p.value("ron"), p.value("mon")
                val = None if r is None or m is None else (r + m) / 2.0
                basis = "volume"
            else:
                pv = p.best(rule_prop, lim.temperature) if lim.temperature else p.best(rule_prop)
                val = None if pv is None else pv.value
                if rule.id == "linear_composition" and pv is not None:
                    basis = d.basis_of_unit(pv.unit) or "mass"
            c = _conversion(p, problem.basis, basis)
            if val is None or c is None:
                ub[i] = 0.0
                issues.append(warning("OPT.COMPONENT_EXCLUDED",
                                      f"{comps[i].material.name} excluded: no {rule_prop} data (or conversion data) "
                                      "for a constrained property"))
                idx_vals.append(None)
                continue
            coef[i] = c
            idx_vals.append(val if linear_combo else rule.index(val))
        for side, bound in (("min", lim.min), ("max", lim.max)):
            if bound is None:
                continue
            if transform == "api":
                bound, side = 141.5 / (bound + 131.5), ("max" if side == "min" else "min")
            g_lim = bound if linear_combo else rule.index(bound)
            increasing = linear_combo or rule.index(bound * 1.001 + 1e-9) > g_lim
            row = [0.0 if v is None else coef[i] * (v - g_lim) for i, v in enumerate(idx_vals)]
            # max spec: Σ c (g - gL) <= 0 if increasing; min spec: >= 0 -> negate
            sign = 1.0 if (side == "max") == increasing else -1.0
            a_ub.append([sign * x for x in row])
            b_ub.append(0.0)
            rows.append((len(a_ub) - 1, report, side))
        reports.append(report)

    cost = np.array([c.cost for c in comps], dtype=float)
    bounds = [(lb[i], ub[i]) for i in range(n)]
    for i, (lo_b, hi_b) in enumerate(bounds):
        if hi_b is not None and lo_b > hi_b:
            if hi_b == 0.0:  # excluded component with a minimum amount
                raise ValidationError(f"{comps[i].material.name} has a minimum amount but lacks data for a "
                                      "constrained property", code="OPT.INFEASIBLE_BOUNDS")
            raise ValidationError(f"{comps[i].material.name}: min amount exceeds max amount")
    a_eq = [np.ones(n)]
    b_eq = [problem.total_amount]
    res = linprog(cost, A_ub=np.array(a_ub) if a_ub else None, b_ub=np.array(b_ub) if b_ub else None,
                  A_eq=np.array(a_eq), b_eq=np.array(b_eq), bounds=bounds, method="highs")
    names = [c.material.id for c in comps]
    if res.status != 0:
        relax = _elastic(cost, a_ub, b_ub, a_eq, b_eq, bounds)
        for (_row_i, rep, side), r in zip(rows, relax, strict=True):
            if r > 1e-9:
                rep.relaxation_needed = (rep.relaxation_needed or 0.0) + r
                rep.satisfied = False
                rep.note = f"{side} limit cannot be met with the available components"
        msg = "no feasible blend: " + "; ".join(f"{r.property_id} ({r.limit})" for r in reports
                                                 if r.relaxation_needed) if any(r.relaxation_needed for r in reports) \
            else f"no feasible blend ({res.message})"
        return OptResult("infeasible", {}, {}, None, reports, None, issues, msg)

    amounts = {names[i]: float(max(res.x[i], 0.0)) for i in range(n)}
    fractions = {k: v / problem.total_amount for k, v in amounts.items()}
    # shadow prices of spec rows (HiGHS marginals: d cost / d b_ub)
    marg = getattr(getattr(res, "ineqlin", None), "marginals", None)
    for row_i, rep, _side in rows:
        if marg is not None and abs(marg[row_i]) > 1e-9:
            rep.binding = True
            rep.shadow_price = float(marg[row_i])
    # ---- verification with the full engine
    unit = _UNITS[problem.basis]
    used = [(c, amounts[c.material.id]) for c in comps if amounts[c.material.id] > 1e-12]
    recipe = BlendRecipe("optimised", problem.name,
                         [BlendComponent(c.material, amt * (1000.0 if unit == "kmol" else 1.0), unit if unit != "kmol"
                                         else "mol") for c, amt in used])
    verification = engine.blend(recipe, BlendOptions())
    spec = Specification("opt", problem.name, tuple(problem.constraints))
    report = check_specification(verification, spec, registry=reg)
    for chk, rep in zip(report.checks, reports, strict=True):  # one report per constraint, same order
        rep.verified_value = chk.value
        rep.satisfied = None if chk.status == "unknown" else chk.status in ("pass", "marginal")
        if chk.status == "marginal":
            rep.note = (rep.note + "; " if rep.note else "") + "within limits but inside the uncertainty band"
    if any(r.kind == "post_check" and r.satisfied is False for r in reports):
        issues.append(warning("OPT.POST_CHECK_VIOLATION", "a constraint not representable in the LP is violated "
                                                          "by the optimum; adjust limits or add blending data"))
    issues.append(info("OPT.SOLVER", f"HiGHS LP: {res.message}"))
    return OptResult("optimal", amounts, fractions, float(res.fun), reports, verification, issues,
                     "optimal blend found")


def _elastic(cost: np.ndarray, a_ub: list[list[float]], b_ub: list[float], a_eq: list[np.ndarray],
             b_eq: list[float], bounds: list[tuple[float, float | None]]) -> list[float]:
    """Minimum total (scaled) relaxation of each inequality row needed for feasibility."""
    m = len(a_ub)
    if m == 0:
        return []
    n = len(cost)
    a = np.array(a_ub, dtype=float)
    scale = np.maximum(np.abs(a).max(axis=1), 1e-12)
    a_s = a / scale[:, None]
    c = np.concatenate([np.zeros(n), np.ones(m)])
    a_ub2 = np.hstack([a_s, -np.eye(m)])
    a_eq2 = np.hstack([np.array(a_eq), np.zeros((len(a_eq), m))])
    res = linprog(c, A_ub=a_ub2, b_ub=np.array(b_ub), A_eq=a_eq2, b_eq=np.array(b_eq),
                  bounds=list(bounds) + [(0, None)] * m, method="highs")
    if res.status != 0:
        return [math.nan] * m
    return [float(s) for s in res.x[n:]]


def _limit_text(lim: SpecLimit, unit: str) -> str:
    parts = []
    if lim.min is not None:
        parts.append(f">= {lim.min:g}")
    if lim.max is not None:
        parts.append(f"<= {lim.max:g}")
    return " and ".join(parts) + f" {unit}"
