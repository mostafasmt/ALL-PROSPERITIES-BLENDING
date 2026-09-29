"""Reactions: parsing, conservation checks, balancing and thermochemistry.

Equation syntax
---------------
``2 H2S + SO2 -> 3 S + 2 H2O``; arrows ``->``, ``=>``, ``→`` (irreversible) or
``<=>``, ``⇌``, ``=`` (reversible). Terms are separated by `` + `` **with
spaces**, so charges stay unambiguous (``H2S + MDEA -> MDEAH^+ + HS^-``).
Coefficients may be integers, decimals or fractions (``3/2 O2``). A species
token that matches a component-database id (``nC4H10``, ``MDEA``) uses that
component's formula and thermochemistry; otherwise it is parsed as a formula.

Thermochemistry (ideal gas, standard state 1 bar)
------------------------------------------------
ΔH°(T) = ΔH°(298.15) + Σ ν_i ∫Cp_i dT,   ΔS°(T) = ΔS°(298.15) + Σ ν_i ∫Cp_i/T dT,
ΔG°(T) = ΔH°(T) - TΔS°(T),  ln K = -ΔG°/(RT)
with ΔS°(298.15) = (ΔH° - ΔG°)/298.15 from formation data. Cp from the Poling
polynomials (constant beyond their range - flagged).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from fractions import Fraction
from functools import reduce
from typing import Any

from apb.core.errors import Issue, ValidationError, info, warning
from apb.reactions.formula import molar_mass, parse_formula
from apb.thermo.components import T_REF, ComponentDB, R, default_db

P_STANDARD = 1e5  # Pa

# Condensed-phase standard data not covered by the ideal-gas database: (ΔHf J/mol, ΔGf J/mol, Cp J/mol/K)
CONDENSED = {
    ("H2O", "l"): (-285830.0, -237140.0, 75.29, "CODATA Key Values (1989); Cp NIST WebBook"),
    ("S", "s"): (0.0, 0.0, 22.64, "standard state (rhombic); Cp NIST WebBook"),
    ("C", "s"): (0.0, 0.0, 8.517, "standard state (graphite); Cp NIST WebBook"),
}

_ARROW = re.compile(r"\s*(<=>|<->|⇌|->|→|=>|=)\s*")
_TERM = re.compile(r"^(?:(\d+(?:\.\d+)?(?:/\d+)?)\s*)?(\S+)$")


@dataclass(frozen=True)
class Species:
    key: str
    formula: str
    elements: dict[str, float]
    charge: int
    phase: str | None
    mw: float
    component_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def resolve_species(token: str, db: ComponentDB | None = None) -> tuple[Species, list[Issue]]:
    db = db or default_db()
    issues: list[Issue] = []
    phase_m = re.search(r"\((g|l|s|aq|cr)\)$", token)
    base = token[: phase_m.start()] if phase_m else token
    phase = phase_m.group(1) if phase_m else None
    comp = db.find(base) if base in [c.id for c in db.all()] else None
    if comp is not None:
        pf = parse_formula(comp.formula)
        phase = phase or ("s" if comp.condensed else "g")
        return Species(token, comp.formula, pf.elements, pf.charge, phase, molar_mass(pf.elements), comp.id), issues
    pf = parse_formula(token)
    formula = token[: phase_m.start()] if phase_m else token
    matches = db.by_formula(formula)
    cid = None
    if len(matches) == 1:
        cid = matches[0].id
        phase = phase or ("s" if matches[0].condensed else "g")
    elif len(matches) > 1:
        issues.append(warning("REACTION.AMBIGUOUS_SPECIES",
                              f"'{token}' matches several database components ({', '.join(m.id for m in matches)}); "
                              "use the component id for thermochemistry", species=token))
    return Species(token, formula, pf.elements, pf.charge, pf.phase or phase, pf.molar_mass, cid), issues


@dataclass
class Reaction:
    reactants: list[tuple[float, Species]]
    products: list[tuple[float, Species]]
    reversible: bool = False
    name: str = ""
    category: str = ""
    notes: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def species(self) -> dict[str, Species]:
        out: dict[str, Species] = {}
        for _, s in self.reactants + self.products:
            out[s.key] = s
        return out

    @property
    def nu(self) -> dict[str, float]:
        """Stoichiometric coefficients: products positive, reactants negative."""
        v: dict[str, float] = {}
        for c, s in self.reactants:
            v[s.key] = v.get(s.key, 0.0) - c
        for c, s in self.products:
            v[s.key] = v.get(s.key, 0.0) + c
        return v

    def residuals(self) -> dict[str, float]:
        res: dict[str, float] = {}
        for key, n in self.nu.items():
            sp = self.species[key]
            for el, cnt in sp.elements.items():
                res[el] = res.get(el, 0.0) + n * cnt
            res["charge"] = res.get("charge", 0.0) + n * sp.charge
        return res

    def is_balanced(self, tol: float = 1e-9) -> bool:
        return all(abs(v) <= tol * max(1.0, max(abs(n) for n in self.nu.values())) for v in self.residuals().values())

    def mass_residual(self) -> float:
        return sum(n * self.species[k].mw for k, n in self.nu.items())

    @property
    def equation(self) -> str:
        def side(terms: list[tuple[float, Species]]) -> str:
            return " + ".join((f"{_fmt(c)} " if c != 1 else "") + s.key for c, s in terms)

        arrow = " <=> " if self.reversible else " -> "
        return side(self.reactants) + arrow + side(self.products)

    def to_dict(self) -> dict[str, Any]:
        return {"equation": self.equation, "name": self.name, "category": self.category,
                "reversible": self.reversible, "nu": self.nu,
                "species": {k: s.to_dict() for k, s in self.species.items()},
                "residuals": self.residuals(), "balanced": self.is_balanced(),
                "mass_residual": self.mass_residual(), "notes": self.notes,
                "issues": [i.to_dict() for i in self.issues]}


def _fmt(c: float) -> str:
    return str(int(c)) if float(c).is_integer() else f"{c:g}"


def _coef(txt: str | None) -> float:
    if not txt:
        return 1.0
    if "/" in txt:
        a, b = txt.split("/")
        return float(a) / float(b)
    return float(txt)


def parse_reaction(equation: str, db: ComponentDB | None = None, *, name: str = "", category: str = "",
                   require_balanced: bool = False) -> Reaction:
    if not isinstance(equation, str) or len(equation) > 500:
        raise ValidationError("reaction equation must be a string of at most 500 characters")
    parts = _ARROW.split(equation.strip())
    if len(parts) != 3:
        raise ValidationError("equation must contain exactly one arrow (->, =>, <=>, =)")
    lhs, arrow, rhs = parts
    reversible = arrow in ("<=>", "<->", "⇌", "=")
    issues: list[Issue] = []

    def side(txt: str) -> list[tuple[float, Species]]:
        terms = [t.strip() for t in re.split(r"\s\+\s", txt) if t.strip()]
        if not terms:
            raise ValidationError("empty side in reaction equation")
        out = []
        for t in terms:
            m = _TERM.match(t)
            if not m:
                raise ValidationError(f"cannot parse term '{t}' (separate terms with ' + ')")
            c = _coef(m.group(1))
            if c <= 0:
                raise ValidationError(f"non-positive coefficient in '{t}'")
            sp, iss = resolve_species(m.group(2), db)
            issues.extend(iss)
            out.append((c, sp))
        return out

    rxn = Reaction(side(lhs), side(rhs), reversible, name, category, issues=issues)
    if not rxn.is_balanced():
        res = {k: round(v, 10) for k, v in rxn.residuals().items() if abs(v) > 1e-9}
        msg = f"reaction is not balanced: residuals {res} (products - reactants)"
        if require_balanced:
            raise ValidationError(msg, code="REACTION.UNBALANCED", residuals=res)
        rxn.issues.append(warning("REACTION.UNBALANCED", msg, residuals=res))
    return rxn


# ----------------------------------------------------------------------------- balancing
def _nullspace(mat: list[list[Fraction]]) -> list[list[Fraction]]:
    rows, cols = len(mat), len(mat[0])
    m = [row[:] for row in mat]
    pivots: list[int] = []
    r = 0
    for c in range(cols):
        piv = next((i for i in range(r, rows) if m[i][c] != 0), None)
        if piv is None:
            continue
        m[r], m[piv] = m[piv], m[r]
        pv = m[r][c]
        m[r] = [v / pv for v in m[r]]
        for i in range(rows):
            if i != r and m[i][c] != 0:
                f = m[i][c]
                m[i] = [a - f * b for a, b in zip(m[i], m[r], strict=True)]
        pivots.append(c)
        r += 1
        if r == rows:
            break
    free = [c for c in range(cols) if c not in pivots]
    basis = []
    for f in free:
        vec = [Fraction(0)] * cols
        vec[f] = Fraction(1)
        for i, pc in enumerate(pivots):
            vec[pc] = -m[i][f]
        basis.append(vec)
    return basis


def balance(reactants: list[str], products: list[str], db: ComponentDB | None = None, *,
            reversible: bool = False, name: str = "") -> Reaction:
    """Find the smallest positive integer coefficients conserving every element and charge."""
    db = db or default_db()
    sps = []
    issues: list[Issue] = []
    for tok in reactants + products:
        sp, iss = resolve_species(tok, db)
        sps.append(sp)
        issues.extend(iss)
    elements = sorted({e for s in sps for e in s.elements})
    nr = len(reactants)
    mat = []
    for el in [*elements, "charge"]:
        row = []
        for j, s in enumerate(sps):
            v = s.charge if el == "charge" else s.elements.get(el, 0.0)
            f = Fraction(str(v)).limit_denominator(10**6)
            row.append(-f if j < nr else f)
        mat.append(row)
    ns = _nullspace(mat)
    if len(ns) == 0:
        raise ValidationError("no balanced reaction exists with these species", code="REACTION.CANNOT_BALANCE")
    if len(ns) > 1:
        raise ValidationError(f"{len(ns)} independent reactions are possible with these species: the balance is "
                              "not unique; specify the reaction explicitly", code="REACTION.AMBIGUOUS_BALANCE")
    vec = ns[0]
    if all(v <= 0 for v in vec):
        vec = [-v for v in vec]
    if any(v <= 0 for v in vec):
        raise ValidationError("balancing requires a species to switch sides (or vanish): check the reactant/"
                              "product assignment", code="REACTION.CANNOT_BALANCE")
    lcm = reduce(lambda a, b: a * b // math.gcd(a, b), [v.denominator for v in vec], 1)
    ints = [int(v * lcm) for v in vec]
    g = reduce(math.gcd, ints)
    ints = [i // g for i in ints]
    rxn = Reaction([(float(ints[j]), sps[j]) for j in range(nr)],
                   [(float(ints[j]), sps[j]) for j in range(nr, len(sps))], reversible, name, issues=issues)
    return rxn


# ----------------------------------------------------------------------------- thermochemistry
@dataclass
class SpeciesThermo:
    hf: float
    gf: float
    cp_const: float | None
    poly: Any | None
    source: str

    def dh(self, t: float) -> float:
        if self.poly is not None:
            return float(self.poly.delta_h(T_REF, t))
        return (self.cp_const or 0.0) * (t - T_REF)

    def ds(self, t: float) -> float:
        if self.poly is not None:
            return float(self.poly.delta_s(T_REF, t))
        return (self.cp_const or 0.0) * math.log(t / T_REF)


def species_thermo(sp: Species, db: ComponentDB | None = None) -> SpeciesThermo | None:
    db = db or default_db()
    cond = CONDENSED.get((sp.formula, sp.phase or ""))
    if cond is not None:
        return SpeciesThermo(cond[0], cond[1], cond[2], None, cond[3])
    if sp.component_id is None:
        return None
    c = db.get(sp.component_id)
    if c.condensed:
        data = CONDENSED.get((c.formula, "s"))
        if data is None:  # pragma: no cover - all condensed DB elements have entries
            return None
        return SpeciesThermo(data[0], data[1], data[2], None, data[3])
    if c.hf_ig_298 is None or c.gf_ig_298 is None:
        return None
    return SpeciesThermo(c.hf_ig_298, c.gf_ig_298, None, c.cp_poly,
                         f"ΔHf: {c.sources.get('hf_ig_298')}; Cp: Poling et al.")


@dataclass
class ReactionThermo:
    complete: bool
    dh298: float | None = None
    dg298: float | None = None
    ds298: float | None = None
    missing: list[str] = field(default_factory=list)
    no_cp: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    _terms: list[tuple[float, SpeciesThermo]] = field(default_factory=list, repr=False)
    _polys: list[Any] = field(default_factory=list, repr=False)

    def dh(self, t: float) -> float:
        self._require()
        return self.dh298 + sum(n * st.dh(t) for n, st in self._terms)  # type: ignore[operator]

    def ds(self, t: float) -> float:
        self._require()
        return self.ds298 + sum(n * st.ds(t) for n, st in self._terms)  # type: ignore[operator]

    def dg(self, t: float) -> float:
        return self.dh(t) - t * self.ds(t)

    def ln_k(self, t: float) -> float:
        return -self.dg(t) / (R * t)

    def extrapolated(self, t: float) -> bool:
        return any(p.extrapolated(t) for p in self._polys)

    def _require(self) -> None:
        if not self.complete:
            raise ValidationError("thermochemical data incomplete for: " + ", ".join(self.missing),
                                  code="REACTION.NO_THERMO")

    def to_dict(self, t: float | None = None) -> dict[str, Any]:
        d: dict[str, Any] = {"complete": self.complete, "dh298_J_mol": self.dh298, "dg298_J_mol": self.dg298,
                             "ds298_J_molK": self.ds298, "missing": self.missing, "no_cp": self.no_cp,
                             "issues": [i.to_dict() for i in self.issues]}
        if t is not None and self.complete:
            d.update({"T": t, "dh_J_mol": self.dh(t), "dg_J_mol": self.dg(t), "ln_k": self.ln_k(t),
                      "k": math.exp(max(min(self.ln_k(t), 700), -700)), "extrapolated": self.extrapolated(t)})
        return d


def reaction_thermo(rxn: Reaction, db: ComponentDB | None = None) -> ReactionThermo:
    db = db or default_db()
    out = ReactionThermo(True)
    dh = dg = 0.0
    for key, n in rxn.nu.items():
        if n == 0:
            continue
        sp = rxn.species[key]
        st = species_thermo(sp, db)
        if st is None:
            out.complete = False
            out.missing.append(key)
            continue
        dh += n * st.hf
        dg += n * st.gf
        out._terms.append((n, st))
        if st.poly is not None:
            out._polys.append(st.poly)
        elif st.cp_const is None:  # pragma: no cover - all SpeciesThermo have Cp
            out.no_cp.append(key)
    if not out.complete:
        out.issues.append(warning("REACTION.NO_THERMO", "no formation data for " + ", ".join(out.missing)
                                  + " (pseudo-species or ions): heat of reaction/equilibrium unavailable"))
        return out
    out.dh298, out.dg298 = dh, dg
    out.ds298 = (dh - dg) / T_REF
    out.issues.append(info("REACTION.THERMO_BASIS", "ideal-gas formation data at 298.15 K, 1 bar; Cp(T) from "
                                                    "Poling polynomials (condensed species: constant Cp)"))
    return out
