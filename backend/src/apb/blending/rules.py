"""Blending rules.

A blending rule maps component values x_i and fractions f_i (on the rule's
basis) to a blend value. Most rules are *index* rules:

    y = g⁻¹( Σ f_i · g(x_i) )

where g is a monotone blending-index transform. Linear rules are the special
case g(x) = x. Rules are registered in a :class:`RuleRegistry` so that new
methods can be plugged in without touching the engine.

References
----------
* Refutas viscosity blending number - as given in e.g. Maples, R.E. (2000)
  Petroleum Refinery Process Economics; ASTM D7152 discusses viscosity blending practice.
* Chevron viscosity blending index - ln(ν)/ln(1000 ν), volume basis (Chevron Research).
* RVP index RVP^1.25 - Stewart, W.E. (1959) Pet. Refiner 38(6), 231; Chevron.
* Flash point index - Wickey, R.O., Chittenden, D.H. (1963) Hydrocarbon Processing 42(6), 157;
  analytical form log10(BI) = -6.1188 + 2414/(T - 42.6), T in K (Riazi 2005, ASTM MNL50).
* Pour / cloud / flash indices T^(1/x), x = 0.08 / 0.05 / -0.06 - Hu, J., Burns, A.M. (1970)
  Hydrocarbon Processing 49(11), 213 (absolute temperature, volume fraction).
* Lorentz-Lorenz specific refraction (n²-1)/(n²+2), volume additive for ideal solutions.
* Le Chatelier (1891) flammability-limit mixing rule, mole fraction of fuel mixture.
* Arrhenius (1887) / Grunberg-Nissan (1949, no interaction term) ln-viscosity mixing.
* Morris, W.E. (1975) interaction method for octane blending (pairwise interaction coefficients).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum

import numpy as np

from apb.core.errors import NotFoundError, ValidationError
from apb.core.provenance import Confidence


class Basis(str, Enum):
    MASS = "mass"
    VOLUME = "volume"
    MOLE = "mole"


class RuleKind(str, Enum):
    LINEAR = "linear"
    INDEX = "index"
    SPECIAL = "special"  # needs extra inputs (interaction coefficients, carbon content, unit basis)
    DERIVED = "derived"  # computed from other blended properties
    DISTILLATION = "distillation"  # read from the blended distillation curve
    NOT_BLENDABLE = "not_blendable"


@dataclass(frozen=True)
class BlendRule:
    id: str
    name: str
    kind: RuleKind
    basis: Basis | None
    reference: str = ""
    equation: str = ""
    forward: Callable[[float], float] | None = None
    inverse: Callable[[float], float] | None = None
    domain_min: float | None = None  # exclusive lower bound for component values
    domain_max: float | None = None
    default_confidence: Confidence = Confidence.MEDIUM
    assumptions: tuple[str, ...] = field(default_factory=tuple)

    def in_domain(self, x: float) -> bool:
        if not math.isfinite(x):
            return False
        if self.domain_min is not None and x <= self.domain_min:
            return False
        return not (self.domain_max is not None and x >= self.domain_max)

    def index(self, x: float) -> float:
        if self.forward is None:
            return x
        return self.forward(x)

    def value_from_index(self, i: float) -> float:
        if self.inverse is None:
            return i
        return self.inverse(i)

    def blend(self, values: np.ndarray, fractions: np.ndarray) -> float:
        """Blend on this rule's basis. ``fractions`` must be normalised on the rule basis."""
        if self.kind not in (RuleKind.LINEAR, RuleKind.INDEX):
            raise ValidationError(f"rule '{self.id}' cannot be applied as a simple index rule")
        for x in values:
            if not self.in_domain(float(x)):
                raise ValidationError(f"value {x:g} outside the domain of rule '{self.name}'", code="RULE.DOMAIN")
        idx = math.fsum(float(f) * self.index(float(x)) for x, f in zip(values, fractions, strict=True))
        return self.value_from_index(idx)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "kind": self.kind.value,
            "basis": None if self.basis is None else self.basis.value, "reference": self.reference,
            "equation": self.equation, "domain_min": self.domain_min, "domain_max": self.domain_max,
            "default_confidence": self.default_confidence.label, "assumptions": list(self.assumptions),
        }


def blend_with_interactions(values: np.ndarray, fractions: np.ndarray, pair_coeffs: np.ndarray) -> float:
    """Morris-type interaction blending: y = Σ f_i x_i + Σ_{i<j} I_ij f_i f_j (I symmetric, zero diagonal)."""
    lin = float(np.dot(fractions, values))
    inter = 0.0
    n = len(values)
    for i in range(n):
        for j in range(i + 1, n):
            inter += pair_coeffs[i, j] * fractions[i] * fractions[j]
    return lin + inter


# ----------------------------------------------------------------------------- index transforms
def _refutas(nu: float) -> float:
    return 14.534 * math.log(math.log(nu + 0.8)) + 10.975


def _refutas_inv(vbn: float) -> float:
    return math.exp(math.exp((vbn - 10.975) / 14.534)) - 0.8


def _chevron_visc(nu: float) -> float:
    return math.log(nu) / math.log(1000.0 * nu)


def _chevron_visc_inv(bi: float) -> float:
    if bi >= 1.0:
        raise ValidationError("Chevron viscosity index >= 1 is outside the valid domain")
    return math.exp(math.log(1000.0) * bi / (1.0 - bi))


def _wc(t_k: float) -> float:
    return 10.0 ** (-6.1188 + 2414.0 / (t_k - 42.6))


def _wc_inv(bi: float) -> float:
    if bi <= 0:
        raise ValidationError("flash point blending index must be positive")
    return 2414.0 / (math.log10(bi) + 6.1188) + 42.6


def _power(n: float) -> tuple[Callable[[float], float], Callable[[float], float]]:
    return (lambda x: x**n), (lambda i: i ** (1.0 / n))


def _ll(n: float) -> float:
    return (n * n - 1.0) / (n * n + 2.0)


def _ll_inv(i: float) -> float:
    if not 0 <= i < 1:
        raise ValidationError("specific refraction outside [0, 1)")
    return math.sqrt((1.0 + 2.0 * i) / (1.0 - i))


_hb_pour = _power(1.0 / 0.08)
_hb_cloud = _power(1.0 / 0.05)
_hb_flash = _power(1.0 / -0.06)
_rvp = _power(1.25)


def builtin_rules() -> list[BlendRule]:
    H, M, L = Confidence.HIGH, Confidence.MEDIUM, Confidence.LOW
    return [
        BlendRule("linear_mass", "Linear, mass-weighted", RuleKind.LINEAR, Basis.MASS,
                  "Conservation of a per-mass quantity", "y = Σ w_i x_i", default_confidence=M),
        BlendRule("linear_volume", "Linear, volume-weighted", RuleKind.LINEAR, Basis.VOLUME,
                  "Conservation of a per-volume quantity (ideal mixing)", "y = Σ v_i x_i", default_confidence=M),
        BlendRule("linear_mole", "Linear, mole-weighted", RuleKind.LINEAR, Basis.MOLE,
                  "Ideal solution (e.g. Raoult's law for vapour pressure)", "y = Σ x_i y_i", default_confidence=M),
        BlendRule("linear_composition", "Linear on the reporting basis", RuleKind.SPECIAL, None,
                  "Conservation of a component: wt% by mass, vol% by volume, mol% by mole",
                  "y = Σ f_i x_i (f on the unit's basis)", default_confidence=H),
        BlendRule("molar_mass", "Number-average molecular weight", RuleKind.INDEX, Basis.MASS,
                  "Definition of number-average molar mass", "1/MW = Σ w_i / MW_i",
                  forward=lambda m: 1.0 / m, inverse=lambda i: 1.0 / i, domain_min=0.0, default_confidence=H),
        BlendRule("refutas", "Refutas viscosity blending number", RuleKind.INDEX, Basis.MASS,
                  "Refutas VBN (see ASTM D7152 for viscosity blending practice)",
                  "VBN = 14.534 ln(ln(ν + 0.8)) + 10.975;  VBN_blend = Σ w_i VBN_i  (ν in cSt, same T)",
                  _refutas, _refutas_inv, domain_min=0.2, default_confidence=M,
                  assumptions=("all component viscosities at the same temperature",)),
        BlendRule("chevron_viscosity", "Chevron viscosity blending index", RuleKind.INDEX, Basis.VOLUME,
                  "Chevron blending index", "BI = ln ν / ln(1000 ν);  BI_blend = Σ v_i BI_i  (ν in cSt)",
                  _chevron_visc, _chevron_visc_inv, domain_min=0.001, default_confidence=M,
                  assumptions=("all component viscosities at the same temperature",)),
        BlendRule("arrhenius_mole", "Arrhenius (ln-linear, mole basis)", RuleKind.INDEX, Basis.MOLE,
                  "Arrhenius (1887); Grunberg-Nissan (1949) without interaction term",
                  "ln μ_blend = Σ x_i ln μ_i", math.log, math.exp, domain_min=0.0, default_confidence=L),
        BlendRule("chevron_rvp", "Chevron RVP blending index", RuleKind.INDEX, Basis.VOLUME,
                  "Stewart (1959); Chevron", "RVP_blend^1.25 = Σ v_i RVP_i^1.25", _rvp[0], _rvp[1],
                  domain_min=-1e-12, default_confidence=M),
        BlendRule("wickey_chittenden", "Wickey-Chittenden flash point index", RuleKind.INDEX, Basis.VOLUME,
                  "Wickey & Chittenden (1963); analytical form per Riazi (2005)",
                  "log10 BI = -6.1188 + 2414/(T - 42.6)  (T in K);  BI_blend = Σ v_i BI_i", _wc, _wc_inv,
                  domain_min=100.0, default_confidence=M),
        BlendRule("hu_burns_flash", "Hu-Burns flash point index", RuleKind.INDEX, Basis.VOLUME,
                  "Hu & Burns (1970)", "T_blend^(-1/0.06) = Σ v_i T_i^(-1/0.06)  (absolute T)",
                  _hb_flash[0], _hb_flash[1], domain_min=0.0, default_confidence=M),
        BlendRule("hu_burns_pour", "Hu-Burns pour point index", RuleKind.INDEX, Basis.VOLUME,
                  "Hu & Burns (1970)", "T_blend^(1/0.08) = Σ v_i T_i^(1/0.08)  (absolute T)",
                  _hb_pour[0], _hb_pour[1], domain_min=0.0, default_confidence=M),
        BlendRule("hu_burns_cloud", "Hu-Burns cloud point index", RuleKind.INDEX, Basis.VOLUME,
                  "Hu & Burns (1970)", "T_blend^(1/0.05) = Σ v_i T_i^(1/0.05)  (absolute T)",
                  _hb_cloud[0], _hb_cloud[1], domain_min=0.0, default_confidence=M),
        BlendRule("lorentz_lorenz", "Lorentz-Lorenz specific refraction", RuleKind.INDEX, Basis.VOLUME,
                  "Lorentz-Lorenz", "(n²-1)/(n²+2) = Σ v_i (n_i²-1)/(n_i²+2)", _ll, _ll_inv,
                  domain_min=0.999999, default_confidence=H),
        BlendRule("log_mass", "Logarithmic, mass-weighted", RuleKind.INDEX, Basis.MASS,
                  "Shell Bitumen Handbook practice for penetration of bitumen blends",
                  "log x_blend = Σ w_i log x_i", math.log, math.exp, domain_min=0.0, default_confidence=M),
        BlendRule("le_chatelier", "Le Chatelier mixing rule", RuleKind.INDEX, Basis.MOLE,
                  "Le Chatelier (1891)", "1/L_mix = Σ y_i / L_i  (y: mole fraction in the fuel mixture)",
                  lambda x: 1.0 / x, lambda i: 1.0 / i, domain_min=0.0, default_confidence=M),
        BlendRule("interaction_volume", "Pairwise interaction (Morris-type), volume", RuleKind.SPECIAL,
                  Basis.VOLUME, "Morris (1975) interaction method",
                  "y = Σ v_i x_i + Σ_{i<j} I_ij v_i v_j  (I_ij from measured 50/50 blends)",
                  default_confidence=M),
        BlendRule("carbon_weighted", "Carbon-mass weighted", RuleKind.SPECIAL, Basis.MASS,
                  "Definition of a carbon-atom fraction", "fa = Σ w_i C_i fa_i / Σ w_i C_i", default_confidence=H),
        BlendRule("derived", "Derived from other blended properties", RuleKind.DERIVED, None,
                  default_confidence=H),
        BlendRule("from_distillation", "Read from blended distillation curve", RuleKind.DISTILLATION, None,
                  "Blended TBP (volume) -> ASTM D86 conversion", default_confidence=M),
        BlendRule("not_blendable", "Not blendable - must be measured or modelled", RuleKind.NOT_BLENDABLE,
                  None, default_confidence=Confidence.UNRELIABLE),
    ]


class RuleRegistry:
    def __init__(self, rules: list[BlendRule] | None = None) -> None:
        self._rules: dict[str, BlendRule] = {}
        for r in rules if rules is not None else builtin_rules():
            self.register(r)

    def register(self, rule: BlendRule, *, replace: bool = False) -> None:
        if rule.id in self._rules and not replace:
            raise ValidationError(f"rule '{rule.id}' already registered")
        self._rules[rule.id] = rule

    def get(self, rule_id: str) -> BlendRule:
        try:
            return self._rules[rule_id]
        except KeyError:
            raise NotFoundError(f"unknown blending rule '{rule_id}'", code="RULE.UNKNOWN", rule=rule_id) from None

    def __contains__(self, rule_id: object) -> bool:
        return rule_id in self._rules

    def all(self) -> list[BlendRule]:
        return list(self._rules.values())
