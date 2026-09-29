"""Reactor models: stoichiometric (conversion/extent), equilibrium and kinetic.

All reactors return outlet flows plus conservation diagnostics that are
checked, not assumed:

* element balance per element (must close to round-off),
* charge balance,
* mass balance,
* energy balance (heat duty) when thermochemical data are complete:
  Q = Σ_out n_i H_i(T_out) - Σ_in n_i H_i(T_in),  H_i(T) = ΔHf_i(298.15) + ∫Cp_i dT.

Flows are in kmol/h; duties are reported in kW.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq, minimize

from apb.core.errors import ConvergenceError, Issue, ValidationError, error, info, warning
from apb.core.validation import check_element_balance
from apb.reactions.stoichiometry import P_STANDARD, Reaction, ReactionThermo, reaction_thermo, species_thermo
from apb.thermo.components import ComponentDB, R, default_db


def _all_species(reactions: list[Reaction], inlet: dict[str, float]) -> dict[str, Any]:
    sp: dict[str, Any] = {}
    for r in reactions:
        for k, s in r.species.items():
            if k in sp and sp[k].elements != s.elements:
                raise ValidationError(f"species key '{k}' used with different formulas")
            sp[k] = s
    unknown = [k for k in inlet if k not in sp]
    if unknown:
        from apb.reactions.stoichiometry import resolve_species
        for k in unknown:
            sp[k] = resolve_species(k)[0]
    return sp


def element_flows(flows: dict[str, float], species: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for k, n in flows.items():
        for el, c in species[k].elements.items():
            out[el] = out.get(el, 0.0) + n * c
        out["charge"] = out.get("charge", 0.0) + n * species[k].charge
    return out


def mass_flow(flows: dict[str, float], species: dict[str, Any]) -> float:
    """kg/h for kmol/h flows."""
    return sum(n * species[k].mw for k, n in flows.items())


@dataclass
class ReactorResult:
    model: str
    inlet: dict[str, float]
    outlet: dict[str, float]
    extents: list[float]
    conversions: dict[str, float]
    yields: dict[str, float] = field(default_factory=dict)  # mol product formed per mol key reactant fed
    selectivities: dict[str, float] = field(default_factory=dict)  # per mol key reactant consumed
    key_reactant: str | None = None
    element_balance: dict[str, dict[str, float]] = field(default_factory=dict)
    mass_in: float = 0.0
    mass_out: float = 0.0
    duty_kw: float | None = None
    t_in: float | None = None
    t_out: float | None = None
    pressure: float | None = None
    profile: dict[str, list[float]] | None = None
    issues: list[Issue] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["issues"] = [i.to_dict() for i in self.issues]
        return d


def _finish(res: ReactorResult, reactions: list[Reaction], species: dict[str, Any], db: ComponentDB,
            key: str | None) -> ReactorResult:
    ein, eout = element_flows(res.inlet, species), element_flows(res.outlet, species)
    res.element_balance = {el: {"in": ein.get(el, 0.0), "out": eout.get(el, 0.0)}
                           for el in sorted(set(ein) | set(eout))}
    res.issues.extend(check_element_balance(ein, eout, rel_tol=1e-9, abs_tol=1e-9))
    res.mass_in, res.mass_out = mass_flow(res.inlet, species), mass_flow(res.outlet, species)
    for k, n in res.outlet.items():
        if n < -1e-9:
            res.issues.append(error("REACTOR.NEGATIVE_FLOW", f"outlet flow of {k} is negative ({n:.4g} kmol/h)"))
    for k, n0 in res.inlet.items():
        if n0 > 0 and any(r.nu.get(k, 0) < 0 for r in reactions):
            res.conversions[k] = (n0 - res.outlet.get(k, 0.0)) / n0
    if key and res.inlet.get(key, 0) > 0:
        res.key_reactant = key
        consumed = res.inlet[key] - res.outlet.get(key, 0.0)
        for k, n in res.outlet.items():
            formed = n - res.inlet.get(k, 0.0)
            if formed > 1e-12 and k != key:
                res.yields[k] = formed / res.inlet[key]
                if consumed > 1e-12:
                    res.selectivities[k] = formed / consumed
    # energy balance
    if res.t_in is not None and res.t_out is not None:
        h_in = _enthalpy_flow(res.inlet, res.t_in, species, db)
        h_out = _enthalpy_flow(res.outlet, res.t_out, species, db)
        if h_in is not None and h_out is not None:
            res.duty_kw = (h_out - h_in) / 3600.0  # Σ n[kmol/h]·H[J/mol] = kJ/h -> kW
            res.issues.append(info("REACTOR.DUTY", f"heat duty {res.duty_kw:.4g} kW "
                                   f"({'heat must be removed' if res.duty_kw < 0 else 'heat must be supplied'}); "
                                   "ideal-gas enthalpies (no mixing/phase-change terms except condensed species)"))
        else:
            res.issues.append(warning("REACTOR.NO_DUTY", "heat duty not computed: formation data missing for some "
                                                         "species"))
    return res


def _enthalpy_flow(flows: dict[str, float], t: float, species: dict[str, Any], db: ComponentDB) -> float | None:
    total = 0.0
    for k, n in flows.items():
        if abs(n) < 1e-15:
            continue
        st = species_thermo(species[k], db)
        if st is None:
            return None
        total += n * (st.hf + st.dh(t))
    return total  # kmol/h x J/mol = kJ/h


# ============================================================================ conversion reactor
@dataclass
class ReactionSpec:
    reaction: Reaction
    conversion: float | None = None  # fractional conversion of key species (0-1)
    key_species: str | None = None
    extent: float | None = None  # kmol/h


def conversion_reactor(inlet: dict[str, float], specs: list[ReactionSpec], *, mode: str = "sequential",
                       t_in: float | None = None, t_out: float | None = None, pressure: float | None = None,
                       db: ComponentDB | None = None) -> ReactorResult:
    """Stoichiometric reactor with specified conversions (of a key reactant) or extents.

    ``sequential``: conversions refer to the key-species flow entering each reaction in turn.
    ``parallel``:   conversions refer to the reactor inlet flow.
    """
    db = db or default_db()
    if mode not in ("sequential", "parallel"):
        raise ValidationError("mode must be 'sequential' or 'parallel'")
    for k, v in inlet.items():
        if not (math.isfinite(v) and v >= 0):
            raise ValidationError(f"inlet flow of {k} must be a non-negative number")
    reactions = [s.reaction for s in specs]
    species = _all_species(reactions, inlet)
    issues: list[Issue] = []
    for s in specs:
        if not s.reaction.is_balanced():
            raise ValidationError(f"reaction '{s.reaction.equation}' is not balanced", code="REACTION.UNBALANCED")
    flows = {k: 0.0 for k in species}
    flows.update(inlet)
    extents: list[float] = []
    key0 = None
    for s in specs:
        nu = s.reaction.nu
        if s.extent is not None:
            xi = s.extent
        else:
            if s.conversion is None or not (0.0 <= s.conversion <= 1.0):
                raise ValidationError("each reaction needs an extent or a conversion in [0, 1]")
            key = s.key_species or next(k for k, v in nu.items() if v < 0)
            if nu.get(key, 0.0) >= 0:
                raise ValidationError(f"key species '{key}' is not a reactant of '{s.reaction.equation}'")
            base = flows[key] if mode == "sequential" else inlet.get(key, 0.0)
            xi = s.conversion * base / -nu[key]
            key0 = key0 or key
        # limiting check
        max_xi = min((flows[k] / -v for k, v in nu.items() if v < 0), default=math.inf)
        if xi > max_xi * (1 + 1e-12):
            limiting = min(((k, flows[k] / -v) for k, v in nu.items() if v < 0), key=lambda t: t[1])[0]
            raise ValidationError(f"specified extent {xi:.6g} kmol/h exceeds the maximum {max_xi:.6g} set by the "
                                  f"limiting reactant {limiting}", code="REACTOR.INFEASIBLE_EXTENT",
                                  limiting=limiting)
        for k, v in nu.items():
            flows[k] += v * xi
            if abs(flows[k]) < 1e-14:
                flows[k] = 0.0
        extents.append(xi)
    res = ReactorResult("conversion", dict(inlet), {k: v for k, v in flows.items()}, extents, {}, t_in=t_in,
                        t_out=t_out if t_out is not None else t_in, pressure=pressure, issues=issues)
    return _finish(res, reactions, species, db, specs[0].key_species or key0 if specs else None)


# ============================================================================ equilibrium reactor
def equilibrium_reactor(inlet: dict[str, float], reactions: list[Reaction], t: float, p: float, *,
                        db: ComponentDB | None = None, k_override: list[float | None] | None = None,
                        t_in: float | None = None) -> ReactorResult:
    """Ideal-gas chemical equilibrium (pure condensed species at unit activity) by Gibbs minimisation in extents.

    Minimises G/RT = Σ_j ξ_j ΔG°_j(T)/RT + Σ_gas n_i ln(y_i P/P°) subject to n_i >= 0; the problem is convex
    for an ideal-gas mixture. Equilibrium constants may be overridden per reaction (``k_override``).
    """
    db = db or default_db()
    if t <= 0 or p <= 0:
        raise ValidationError("temperature and pressure must be positive")
    species = _all_species(reactions, inlet)
    keys = list(species)
    n0 = np.array([inlet.get(k, 0.0) for k in keys], dtype=float)
    if np.any(n0 < 0):
        raise ValidationError("inlet flows must be non-negative")
    nu = np.array([[r.nu.get(k, 0.0) for r in reactions] for k in keys])  # species x reactions
    condensed = np.array([species[k].phase in ("s", "l", "cr") for k in keys])
    issues: list[Issue] = []
    lnk = []
    thermos: list[ReactionThermo] = []
    for j, r in enumerate(reactions):
        if not r.is_balanced():
            raise ValidationError(f"reaction '{r.equation}' is not balanced")
        ko = None if k_override is None else k_override[j]
        th = reaction_thermo(r, db)
        thermos.append(th)
        if ko is not None:
            if ko <= 0:
                raise ValidationError("equilibrium constants must be positive")
            lnk.append(math.log(ko))
            issues.append(info("EQUILIBRIUM.K_OVERRIDE", f"{r.equation}: user-supplied K = {ko:g}"))
        else:
            if not th.complete:
                raise ValidationError(f"no thermochemical data for {', '.join(th.missing)} in '{r.equation}'; "
                                      "supply K explicitly", code="EQUILIBRIUM.NO_THERMO")
            lnk.append(th.ln_k(t))
            if th.extrapolated(t):
                issues.append(warning("EQUILIBRIUM.CP_EXTRAPOLATED", f"{r.equation}: Cp polynomials extrapolated "
                                                                     f"at {t:g} K"))
    lnk_a = np.array(lnk)
    lnp = math.log(p / P_STANDARD)
    eps = 1e-300

    def moles(xi: np.ndarray) -> np.ndarray:
        return n0 + nu @ xi

    def gibbs(xi: np.ndarray) -> float:
        n = np.maximum(moles(xi), 0.0)
        ng = n[~condensed]
        ntot = ng.sum()
        g = -float(lnk_a @ xi)
        if ntot > 0:
            g += float(np.sum(ng * (np.log(np.maximum(ng, eps) / ntot) + lnp)))
        return g

    # feasible bounds for each extent (single-reaction limits)
    nr = len(reactions)
    x0 = np.zeros(nr)
    cons = [{"type": "ineq", "fun": (lambda xi, i=i: moles(xi)[i]), "jac": (lambda xi, i=i: nu[i])}
            for i in range(len(keys))]
    if nr == 1:
        col = nu[:, 0]
        lo = max((-n0[i] / col[i] for i in range(len(keys)) if col[i] > 0), default=-1e12)
        hi = min((-n0[i] / col[i] for i in range(len(keys)) if col[i] < 0), default=1e12)
        if not hi > lo:
            raise ValidationError("no feasible extent: missing reactants and products")

        def resid(x: float) -> float:
            n = moles(np.array([x]))
            ng = np.maximum(n[~condensed], eps)
            ntot = ng.sum()
            val = -lnk_a[0]
            for i in range(len(keys)):
                if condensed[i]:
                    continue
                if col[i] != 0:
                    val += col[i] * (math.log(max(n[i], eps) / ntot) + lnp)
            return val

        span = hi - lo
        a, b = lo + 1e-12 * span, hi - 1e-12 * span
        fa, fb = resid(a), resid(b)
        if fa * fb < 0:
            xi = np.array([brentq(resid, a, b, xtol=1e-14 * max(1.0, span), maxiter=500)])
        else:  # equilibrium at a bound (complete conversion or a condensed phase disappears)
            xi = np.array([a if abs(fa) < abs(fb) else b])
            if condensed.any():
                issues.append(info("EQUILIBRIUM.PHASE_BOUND", "equilibrium lies at a bound (condensed species "
                                                              "absent or reaction complete)"))
    else:
        res = minimize(gibbs, x0, method="SLSQP", constraints=cons, options={"ftol": 1e-14, "maxiter": 2000})
        if not res.success:
            raise ConvergenceError(f"Gibbs minimisation failed: {res.message}")
        xi = res.x
    n = moles(xi)
    n[np.abs(n) < 1e-14] = 0.0
    outlet = {k: float(n[i]) for i, k in enumerate(keys)}
    # verify: reaction quotient vs K
    ng = np.maximum(n[~condensed], eps)
    ntot = ng.sum()
    approach = []
    for j, r in enumerate(reactions):
        lnq = 0.0
        for i in range(len(keys)):
            if condensed[i] or nu[i, j] == 0:
                continue
            lnq += nu[i, j] * (math.log(max(n[i], eps) / ntot) + lnp)
        approach.append({"equation": r.equation, "ln_K": float(lnk_a[j]), "ln_Q": float(lnq),
                         "K": math.exp(max(min(lnk_a[j], 700), -700))})
    result = ReactorResult("equilibrium", dict(inlet), outlet, [float(x) for x in xi], {}, t_in=t_in or t,
                           t_out=t, pressure=p, issues=issues, extra={"equilibrium": approach})
    return _finish(result, reactions, species, db, None)


# ============================================================================ kinetic reactor
@dataclass
class RateLaw:
    """Power-law rate r = a(t) k0 exp(-Ea/RT) Π C_i^order_i  [kmol/(m3 h)], C in kmol/m3.

    If ``reversible`` the net rate is r_f (1 - Q/K) with K from thermochemistry (ideal gas, concentrations
    converted to partial pressures) - thermodynamically consistent approach to equilibrium.
    """

    reaction: Reaction
    k0: float
    ea: float  # J/mol
    orders: dict[str, float] | None = None
    reversible: bool = False

    def order(self) -> dict[str, float]:
        if self.orders is not None:
            return self.orders
        return {k: -v for k, v in self.reaction.nu.items() if v < 0}


def _deactivation(kind: str | None, kd: float, t: float) -> float:
    if kind in (None, "none"):
        return 1.0
    if kind == "exponential":
        return math.exp(-kd * t)
    if kind == "hyperbolic":
        return 1.0 / (1.0 + kd * t)
    raise ValidationError("deactivation must be 'none', 'exponential' or 'hyperbolic'")


def kinetic_reactor(inlet: dict[str, float], laws: list[RateLaw], *, reactor: str = "pfr", t: float,
                    p: float = 101325.0, volume: float, phase: str = "gas", volumetric_flow: float | None = None,
                    residence_time: float | None = None, deactivation: str | None = None, kd: float = 0.0,
                    time_on_stream: float = 0.0, n_points: int = 50, db: ComponentDB | None = None) -> ReactorResult:
    """Isothermal kinetic reactor.

    * ``pfr``: dF_i/dV = Σ ν_ij r_j, V from 0 to ``volume`` [m3]; F in kmol/h. Gas: C_i = y_i P/(RT);
      liquid: C_i = F_i / Q with constant volumetric flow Q [m3/h].
      Catalyst activity a = f(time_on_stream).
    * ``batch``: dN_i/dt = V Σ ν_ij r_j over ``residence_time`` [h]; ``inlet`` holds initial kmol,
      activity decays with batch time.
    """
    db = db or default_db()
    if t <= 0 or volume <= 0:
        raise ValidationError("temperature and volume must be positive")
    reactions = [law.reaction for law in laws]
    species = _all_species(reactions, inlet)
    keys = list(species)
    idx = {k: i for i, k in enumerate(keys)}
    y0 = np.array([inlet.get(k, 0.0) for k in keys], dtype=float)
    nu = np.array([[law.reaction.nu.get(k, 0.0) for law in laws] for k in keys])
    kf = np.array([law.k0 * math.exp(-law.ea / (R * t)) for law in laws])
    lnk = []
    for law in laws:
        if law.reversible:
            th = reaction_thermo(law.reaction, db)
            if not th.complete:
                raise ValidationError("reversible rate law needs thermochemical data for all species")
            lnk.append(th.ln_k(t))
        else:
            lnk.append(None)
    if reactor == "pfr" and phase == "liquid" and not volumetric_flow:
        raise ValidationError("liquid PFR requires the volumetric flow [m3/h]")
    if reactor == "batch" and not residence_time:
        raise ValidationError("batch reactor requires the batch time [h]")

    def conc(y: np.ndarray) -> np.ndarray:
        yy = np.maximum(y, 0.0)
        if reactor == "batch":
            return yy / volume
        if phase == "gas":
            tot = yy.sum()
            return (yy / tot) * p / (R * t) / 1000.0 if tot > 0 else yy * 0  # kmol/m3
        return yy / volume_flow_guard(volumetric_flow)

    def rates(y: np.ndarray, time: float) -> np.ndarray:
        c = conc(y)
        a = _deactivation(deactivation, kd, time if reactor == "batch" else time_on_stream)
        r = np.zeros(len(laws))
        for j, law in enumerate(laws):
            rf = kf[j] * a
            for k, o in law.order().items():
                rf *= max(c[idx[k]], 0.0) ** o
            if lnk[j] is not None:
                # Q in partial-pressure terms (bar) for ideal gas
                lnq = 0.0
                ptot = p / P_STANDARD
                tot = max(np.maximum(y, 0).sum(), 1e-300)
                for k, v in law.reaction.nu.items():
                    if v != 0:
                        lnq += v * math.log(max(y[idx[k]], 1e-300) / tot * ptot)
                rf *= 1.0 - math.exp(min(lnq - lnk[j], 50.0))
            r[j] = rf
        return r

    def rhs(x: float, y: np.ndarray) -> np.ndarray:
        r = rates(y, x)
        return nu @ r * (volume if reactor == "batch" else 1.0)

    span = (0.0, residence_time if reactor == "batch" else volume)
    sol = solve_ivp(rhs, span, y0, method="LSODA", rtol=1e-8, atol=1e-12,
                    t_eval=np.linspace(span[0], span[1], n_points))
    if not sol.success:
        raise ConvergenceError(f"kinetic integration failed: {sol.message}")
    out = {k: float(max(sol.y[i, -1], 0.0)) for k, i in idx.items()}
    # extents from the linear system nu @ xi = n_out - n_in (least squares; exact for independent reactions)
    xi, *_ = np.linalg.lstsq(nu, sol.y[:, -1] - y0, rcond=None)
    profile = {"x": sol.t.tolist(), **{k: sol.y[i].tolist() for k, i in idx.items()}}
    res = ReactorResult(f"kinetic-{reactor}", dict(inlet), out, [float(v) for v in xi], {}, t_in=None, t_out=None,
                        pressure=p, profile=profile,
                        issues=[info("KINETIC.ISOTHERMAL", f"isothermal {reactor.upper()} at {t:g} K; activity "
                                                           f"model: {deactivation or 'none'}")])
    return _finish(res, reactions, species, db, None)


def volume_flow_guard(q: float | None) -> float:
    if not q or q <= 0:
        raise ValidationError("volumetric flow must be positive")
    return q
