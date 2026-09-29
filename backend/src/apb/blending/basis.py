"""Blend recipe amounts -> mass, volume and mole fractions.

Amounts may be given as fractions (wt%, vol%, mol%), batch quantities (kg,
m³, bbl, kmol, Nm³) or flow rates (kg/h, bbl/d, kmol/h, MMSCFD). All
components of one blend must use the same *class* (all fractions, all
quantities, or all flows); within a class, different units and bases may be
mixed (each is converted with that component's own density or molar mass).

Liquid volumes refer to 15 °C. Volume fractions of an all-gas blend are taken
equal to mole fractions (ideal gas at common T, P) - reported as an assumption.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from apb.core.errors import Issue, ValidationError, info, warning
from apb.core.provenance import Conditions, Confidence, DataQuality, PropertyValue, Source, weakest_quality
from apb.core.units import MASS_FRACTION, MOLE_FRACTION, VOLUME_FRACTION, parse_unit
from apb.core.validation import check_flow
from apb.correlations.petroleum import WATER_DENSITY_60F, density_at
from apb.models.material import Material, Phase, PropertySet

T15 = 288.15
T60F = (60.0 + 459.67) / 1.8  # 288.7055... K
_TOL = 0.05  # K


class AmountClass:
    FRACTION = "fraction"
    QUANTITY = "quantity"
    FLOW = "flow"


_DIM_MASS = (0, 1, 0, 0, 0, 0)
_DIM_VOL = (3, 0, 0, 0, 0, 0)
_DIM_MOL = (0, 0, 0, 0, 1, 0)


def classify_amount_unit(unit: str) -> tuple[str, str, float]:
    """Return (amount class, basis, factor to SI) for an amount unit.

    basis is 'mass' | 'volume' | 'mole'; SI is kg, m³, mol (per second for flows),
    or a plain fraction (0-1) for fraction units.
    """
    u = parse_unit(unit)
    if u.kind in (MASS_FRACTION, VOLUME_FRACTION, MOLE_FRACTION):
        basis = {MASS_FRACTION: "mass", VOLUME_FRACTION: "volume", MOLE_FRACTION: "mole"}[u.kind]
        return AmountClass.FRACTION, basis, u.factor
    if u.kind is not None:
        raise ValidationError(f"'{unit}' is not a valid blend amount unit")
    dim = u.dim
    base = dim[:2] + (0,) + dim[3:]
    t_exp = dim[2]
    if t_exp not in (0, -1):
        raise ValidationError(f"'{unit}' is not a quantity or flow unit")
    for ref, basis in ((_DIM_MASS, "mass"), (_DIM_VOL, "volume"), (_DIM_MOL, "mole")):
        if base == ref:
            cls = AmountClass.QUANTITY if t_exp == 0 else AmountClass.FLOW
            return cls, basis, u.factor
    if dim == (0, 0, 0, 0, 0, 0):
        raise ValidationError(
            f"'{unit}' has no basis: use wt%, vol% or mol% (or a mass, volume or molar quantity/flow)",
            code="BLEND.AMBIGUOUS_BASIS")
    raise ValidationError(f"'{unit}' is not a mass, volume or molar quantity/flow", code="BLEND.BAD_UNIT")


# ---------------------------------------------------------------------------- property augmentation
def _pv(pid: str, value: float, unit: str, quality: DataQuality, conf: Confidence, method: str,
        t: float | None = None, src: PropertyValue | None = None) -> PropertyValue:
    unc = None
    if src is not None and src.uncertainty is not None and src.uncertainty.std is not None and src.value:
        from apb.core.provenance import Uncertainty
        unc = Uncertainty(std=abs(value) * src.uncertainty.std / abs(src.value), basis="propagated (relative)")
    return PropertyValue(pid, value, unit, quality, conf, unc, Source("calculation", method=method),
                         Conditions(t), method)


def augment(material: Material) -> tuple[PropertySet, list[Issue]]:
    """Return an effective property set with exactly-derivable basic properties filled in.

    * density at 15 °C  <-  density at another T (ASTM D1250-80) | SG 60/60 | API
    * SG 60/60          <-  density at 15 °C | API
    * API               <-  SG
    Derived entries never replace user data; they are labelled with their method.
    """
    props = material.properties.copy()
    issues: list[Issue] = []
    if material.phase == Phase.GAS:
        return props, issues
    cls = material.vcf_class
    d15 = props.best("density", T15, _TOL)
    sg = props.best("specific_gravity")
    api = props.best("api_gravity")
    if sg is None and api is not None:
        v = 141.5 / (api.value + 131.5)
        sg = _pv("specific_gravity", v, "-", weakest_quality([api.quality, DataQuality.CALCULATED]),
                 api.confidence, "SG = 141.5/(API + 131.5)")
        props.add(sg)
    if d15 is None:
        other = [pv for pv in props.all("density") if pv.conditions.temperature is not None]
        if other:
            src = sorted(other, key=lambda c: (c.quality.rank, abs((c.conditions.temperature or T15) - T15)))[0]
            v = density_at(src.value, src.conditions.temperature or T15, T15, cls)
            d15 = _pv("density", v, "kg/m3", weakest_quality([src.quality, DataQuality.CORRELATED]),
                      min(src.confidence, Confidence.HIGH),
                      f"ASTM D1250-80 thermal expansion ({cls}) from "
                      f"{(src.conditions.temperature or T15) - 273.15:g} °C", T15, src)
            props.add(d15)
            issues.append(info("BASIS.DENSITY_REFERENCED",
                               f"{material.name}: density referred to 15 °C with ASTM D1250-80 ({cls} class)",
                               material=material.id))
        elif sg is not None:
            rho60 = sg.value * WATER_DENSITY_60F
            v = density_at(rho60, T60F, T15, cls)
            d15 = _pv("density", v, "kg/m3", weakest_quality([sg.quality, DataQuality.CALCULATED]), sg.confidence,
                      "ρ15 from SG 60/60 °F (ρw,60F = 999.016 kg/m³) + ASTM D1250-80 60 °F -> 15 °C", T15, sg)
            props.add(d15)
    if sg is None and d15 is not None:
        rho60 = density_at(d15.value, T15, T60F, cls)
        sg = _pv("specific_gravity", rho60 / WATER_DENSITY_60F, "-",
                 weakest_quality([d15.quality, DataQuality.CALCULATED]), d15.confidence,
                 "SG 60/60 °F from ρ15 via ASTM D1250-80", None, d15)
        props.add(sg)
    if api is None and sg is not None:
        props.add(_pv("api_gravity", 141.5 / sg.value - 131.5, "-",
                      weakest_quality([sg.quality, DataQuality.CALCULATED]), sg.confidence,
                      "API = 141.5/SG - 131.5"))
    return props, issues


# ---------------------------------------------------------------------------- fractions
@dataclass
class FractionSet:
    material_ids: list[str]
    names: list[str]
    mass: np.ndarray | None
    volume: np.ndarray | None
    mole: np.ndarray | None
    amount_class: str
    input_basis: list[str]
    total_mass: float | None = None  # kg or kg/s
    total_volume: float | None = None  # m3 or m3/s (ideal, 15 °C)
    total_moles: float | None = None  # mol or mol/s
    issues: list[Issue] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)

    def get(self, basis: str) -> np.ndarray | None:
        return {"mass": self.mass, "volume": self.volume, "mole": self.mole}[basis]

    def to_dict(self) -> dict:
        def arr(a: np.ndarray | None) -> list[float] | None:
            return None if a is None else [float(x) for x in a]

        return {
            "material_ids": self.material_ids, "names": self.names, "mass": arr(self.mass),
            "volume": arr(self.volume), "mole": arr(self.mole), "amount_class": self.amount_class,
            "input_basis": self.input_basis, "total_mass": self.total_mass, "total_volume": self.total_volume,
            "total_moles": self.total_moles, "issues": [i.to_dict() for i in self.issues],
            "assumptions": self.assumptions,
        }


def compute_fractions(materials: list[Material], props: list[PropertySet], amounts: list[float],
                      units: list[str], *, normalize: bool = False, sum_tol_pct: float = 0.5) -> FractionSet:
    """Convert recipe amounts to mass/volume/mole fractions.

    ``props`` are the (augmented) property sets aligned with ``materials``.
    """
    n = len(materials)
    if n == 0:
        raise ValidationError("a blend needs at least one component", code="BLEND.EMPTY")
    if not (len(props) == len(amounts) == len(units) == n):
        raise ValidationError("materials, amounts and units must have equal length")
    ids = [m.id for m in materials]
    if len(set(ids)) != n:
        raise ValidationError("each material may appear only once in a blend (combine duplicate lines)",
                              code="BLEND.DUPLICATE")
    issues: list[Issue] = []
    assumptions: list[str] = []
    classes, bases, si = [], [], []
    for m, a, u in zip(materials, amounts, units, strict=True):
        blocking = check_flow(f"amount of {m.name}", a)
        if blocking:
            raise ValidationError(blocking[0].message, code=blocking[0].code, material=m.id)
        c, b, f = classify_amount_unit(u)
        classes.append(c)
        bases.append(b)
        si.append(a * f)
    if len(set(classes)) > 1:
        raise ValidationError("mix of fractions, batch quantities and flow rates in one blend; use one kind",
                              code="BLEND.MIXED_AMOUNTS")
    cls = classes[0]
    if cls == AmountClass.FRACTION and len(set(bases)) > 1:
        raise ValidationError("fractions on different bases (e.g. wt% and vol%) cannot be combined",
                              code="BLEND.MIXED_BASES")
    if math.fsum(si) <= 0:
        raise ValidationError("total blend amount is zero", code="BLEND.ZERO")
    if cls == AmountClass.FRACTION:
        total = math.fsum(si)
        if abs(total - 1.0) * 100.0 > sum_tol_pct and not normalize:
            raise ValidationError(f"fractions sum to {total * 100:.4g} %, not 100 % (enable 'normalize' to "
                                  "rescale deliberately)", code="BLEND.FRACTION_SUM", total=total)
        if abs(total - 1.0) > 1e-12:
            issues.append(warning("BLEND.NORMALIZED", f"fractions summed to {total * 100:.6g} % and were "
                                                      "normalised to 100 %", total=total))

    rho = [p.value("density", T15) for p in props]
    mw = [p.value("molecular_weight") for p in props]
    gas = [m.phase == Phase.GAS for m in materials]
    all_gas = all(gas)
    if any(gas) and not all_gas:
        if cls == AmountClass.FRACTION and bases[0] == "volume":
            gases = ", ".join(m.name for m, g in zip(materials, gas, strict=True) if g)
            raise ValidationError(
                f"vol% cannot combine gas components ({gases}) with liquids or solids: a gas volume and a liquid "
                "volume are not on a common basis. Give the recipe in wt% / mol% (or mass / molar amounts).",
                code="BLEND.PHASE_BASIS", gases=gases)
        issues.append(warning("BLEND.MIXED_PHASE", "blend contains gas and condensed components: volume fractions "
                                                   "are unavailable and phase-specific properties (viscosity, "
                                                   "flash point, density, ...) are reported as not applicable"))

    def missing(values: list[float | None]) -> list[str]:
        return [materials[i].name for i, v in enumerate(values) if v is None or v <= 0]

    # ---- convert each component's amount to mass
    mass: list[float | None] = []
    for i, (b, q) in enumerate(zip(bases, si, strict=True)):
        if b == "mass":
            mass.append(q)
        elif b == "volume":
            if gas[i] and cls != AmountClass.FRACTION:
                raise ValidationError(f"{materials[i].name} is a gas: give a mass or standard-volume (Nm3, Sm3, SCF) "
                                      "amount instead of an actual volume", code="BLEND.GAS_VOLUME")
            if gas[i] and all_gas:
                mass.append(q * mw[i] if mw[i] else None)  # vol% of ideal gases == mol%
            else:
                mass.append(q * rho[i] if rho[i] else None)
        else:  # mole
            mass.append(q * mw[i] / 1000.0 if mw[i] else None)  # mol * g/mol -> kg
    if any(x is None for x in mass):
        need = "molecular weight" if bases[0] == "mole" or all_gas else "density at 15 °C"
        miss = [materials[i].name for i, x in enumerate(mass) if x is None]
        raise ValidationError(f"cannot convert amounts to a common basis: {need} missing for {', '.join(miss)}",
                              code="BLEND.CONVERSION_DATA", missing=miss)
    m_arr = np.array(mass, dtype=float)
    total_mass = float(m_arr.sum())
    w = m_arr / total_mass

    # ---- volume fractions
    v_frac = None
    total_volume = None
    if all_gas:
        if all(x for x in mw):
            n_arr = m_arr / np.array(mw, dtype=float) * 1000.0
            v_frac = n_arr / n_arr.sum()
            assumptions.append("gas blend: volume fractions = mole fractions (ideal gas, same T and P)")
    elif not missing(rho) and not any(gas):
        vol = m_arr / np.array(rho, dtype=float)
        total_volume = float(vol.sum())
        v_frac = vol / total_volume
        assumptions.append("liquid volumes at 15 °C; ideal volumetric mixing (no shrinkage) for fractions")
    else:
        issues.append(info("BLEND.NO_VOLUME_BASIS",
                           "volume fractions unavailable (density missing for: "
                           f"{', '.join(missing(rho)) or 'gas components'}); volume-based rules cannot be applied"))

    # ---- mole fractions
    x_frac = None
    total_moles = None
    if not missing(mw):
        n_arr = m_arr / np.array(mw, dtype=float) * 1000.0
        total_moles = float(n_arr.sum())
        x_frac = n_arr / total_moles
    else:
        issues.append(info("BLEND.NO_MOLE_BASIS",
                           f"mole fractions unavailable (molecular weight missing for: {', '.join(missing(mw))})"))

    fs = FractionSet(ids, [m.name for m in materials], w, v_frac, x_frac, cls, bases, issues=issues,
                     assumptions=assumptions)
    if cls != AmountClass.FRACTION:
        fs.total_mass, fs.total_volume, fs.total_moles = total_mass, total_volume, total_moles
    return fs
