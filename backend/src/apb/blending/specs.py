"""Product specification compliance with uncertainty-aware verdicts.

Verdicts
--------
* ``pass``     - value within limits and the expanded uncertainty band (k=2) too
* ``marginal`` - value within limits but the uncertainty band crosses a limit:
                 compliance cannot be confirmed by calculation; measure
* ``fail``     - value outside limits
* ``unknown``  - no value (missing data, not blendable) or range straddles a limit

Built-in specification sets are **illustrative subsets** of public standards
to demonstrate the workflow. They are not complete and may not reflect the
current edition; always verify against the governing document.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from apb.blending.engine import BlendResult
from apb.core.units import convert
from apb.models.material import Material
from apb.properties.catalog import default_registry
from apb.properties.registry import PropertyRegistry


@dataclass(frozen=True)
class SpecLimit:
    property_id: str
    min: float | None = None  # canonical unit
    max: float | None = None
    temperature: float | None = None  # K, for temperature-dependent properties
    test_method: str = ""
    note: str = ""
    basis: str | None = None  # composition properties: 'mass' | 'volume' | 'mole'


@dataclass(frozen=True)
class Specification:
    id: str
    name: str
    limits: tuple[SpecLimit, ...]
    source: str = ""
    disclaimer: str = ("Illustrative subset of the standard for demonstration; verify every limit against the "
                       "current edition before use.")

    def to_dict(self, registry: PropertyRegistry | None = None) -> dict[str, Any]:
        reg = registry or default_registry()
        out = []
        for lim in self.limits:
            d = reg.get(lim.property_id)
            unit = {"mass": "wt%", "volume": "vol%", "mole": "mol%"}.get(lim.basis or "", d.canonical_unit)
            out.append({"property_id": lim.property_id, "name": d.name, "unit": unit, "min": lim.min,
                        "max": lim.max, "temperature": lim.temperature, "test_method": lim.test_method,
                        "note": lim.note})
        return {"id": self.id, "name": self.name, "source": self.source, "disclaimer": self.disclaimer,
                "limits": out}


@dataclass
class SpecCheck:
    property_id: str
    name: str
    unit: str
    min: float | None
    max: float | None
    value: float | None
    low: float | None
    high: float | None
    expanded_uncertainty: float | None
    status: str
    margin: float | None
    message: str
    temperature: float | None = None
    uncertainty_lower_bound: bool = False  # some inputs had no stated uncertainty: the true band is wider

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class SpecReport:
    spec_id: str
    spec_name: str
    checks: list[SpecCheck] = field(default_factory=list)

    @property
    def status(self) -> str:
        states = {c.status for c in self.checks}
        for s in ("fail", "unknown", "marginal"):
            if s in states:
                return s
        return "pass"

    def to_dict(self) -> dict[str, Any]:
        return {"spec_id": self.spec_id, "spec_name": self.spec_name, "status": self.status,
                "checks": [c.to_dict() for c in self.checks]}


def _lookup(target: BlendResult | Material, pid: str, t: float | None
            ) -> tuple[float | None, float | None, float | None, float | None, str | None, bool]:
    """(value, low, high, std, unit, std_is_lower_bound) from a blend result or a material."""
    if isinstance(target, BlendResult):
        r = target.get(pid, t)
        if r is None:
            return None, None, None, None, None, False
        std = None if r.uncertainty is None else r.uncertainty.std
        return r.value, r.low, r.high, std, r.unit, bool(r.uncertainty and r.uncertainty.lower_bound)
    pv = target.properties.best(pid, t) if t is not None else target.properties.best(pid)
    if pv is None:
        return None, None, None, None, None, False
    std = None if pv.uncertainty is None else pv.uncertainty.std
    return pv.value, None, None, std, pv.unit, bool(pv.uncertainty and pv.uncertainty.lower_bound)


def check_specification(target: BlendResult | Material, spec: Specification, *, coverage: float = 2.0,
                        registry: PropertyRegistry | None = None) -> SpecReport:
    reg = registry or default_registry()
    report = SpecReport(spec.id, spec.name)
    for lim in spec.limits:
        d = reg.get(lim.property_id)
        value, low, high, std, unit, lower_bound = _lookup(target, lim.property_id, lim.temperature)
        u = None if std is None else coverage * std
        if d.is_composition and lim.basis and unit is not None and d.basis_of_unit(unit) != lim.basis:
            report.checks.append(SpecCheck(lim.property_id, d.name, unit, lim.min, lim.max, value, low, high, u,
                                           "unknown", None, f"value reported in {unit} but the limit is on a "
                                           f"{lim.basis} basis - cannot compare without species data",
                                           lim.temperature))
            continue
        lo_l = -float("inf") if lim.min is None else lim.min
        hi_l = float("inf") if lim.max is None else lim.max
        # values equal to a limit within floating-point resolution are on-spec
        if lim.min is not None:
            lo_l -= 1e-9 * max(1.0, abs(lim.min))
        if lim.max is not None:
            hi_l += 1e-9 * max(1.0, abs(lim.max))
        status, margin, msg = "unknown", None, ""
        if value is not None:
            margin = min(value - (lim.min if lim.min is not None else -float("inf")),
                         (lim.max if lim.max is not None else float("inf")) - value)
            if value < lo_l or value > hi_l:
                status, msg = "fail", "outside specification"
            elif u is not None and (value - u < lo_l or value + u > hi_l):
                status, msg = "marginal", (f"within limits but the ±{u:.3g} (k={coverage:g}) uncertainty band crosses "
                                           "a limit - confirm by measurement")
            else:
                status = "pass"
                msg = "within limits" + ("" if u is not None else " (uncertainty not quantified)")
                if u is not None and lower_bound:
                    msg += " (uncertainty is a lower bound: some inputs have no stated uncertainty)"
        elif low is not None and high is not None:
            if low >= lo_l and high <= hi_l:
                status, msg = "pass", "entire estimated range within limits"
            elif high < lo_l or low > hi_l:
                status, msg = "fail", "entire estimated range outside limits"
            else:
                status, msg = "unknown", "estimated range straddles a limit - measure missing component data"
        else:
            msg = "no value available"
        shown_unit = unit or {"mass": "wt%", "volume": "vol%", "mole": "mol%"}.get(lim.basis or "",
                                                                                    d.canonical_unit)
        report.checks.append(SpecCheck(lim.property_id, d.name, shown_unit, lim.min, lim.max, value, low, high,
                                       u, status, margin, msg, lim.temperature, lower_bound and u is not None))
    return report


def _c(v: float) -> float:
    return convert(v, "degC", "K")


BUILTIN_SPECS: dict[str, Specification] = {s.id: s for s in [
    Specification("en590_diesel", "Automotive diesel (EN 590, selected limits)", (
        SpecLimit("density", 820.0, 845.0, 288.15, "EN ISO 12185"),
        SpecLimit("cetane_number", 51.0, None, None, "EN ISO 5165"),
        SpecLimit("cetane_index", 46.0, None, None, "EN ISO 4264"),
        SpecLimit("sulfur", None, 10.0 * 1e-4, None, "EN ISO 20846", "10 mg/kg"),
        SpecLimit("flash_point", _c(55.0), None, None, "EN ISO 2719", "> 55 °C"),
        SpecLimit("kinematic_viscosity", 2.0, 4.5, 313.15, "EN ISO 3104", "at 40 °C"),
        SpecLimit("polyaromatics", None, 8.0, None, "EN 12916", "wt%", "mass"),
        SpecLimit("e250", None, 65.0, None, "EN ISO 3405", "< 65 vol% recovered at 250 °C"),
        SpecLimit("e350", 85.0, None, None, "EN ISO 3405"),
        SpecLimit("d86_t95", None, _c(360.0), None, "EN ISO 3405"),
    ), "EN 590"),
    Specification("en228_gasoline", "Unleaded petrol (EN 228, selected limits, summer class A)", (
        SpecLimit("ron", 95.0, None, None, "EN ISO 5164"),
        SpecLimit("mon", 85.0, None, None, "EN ISO 5163"),
        SpecLimit("density", 720.0, 775.0, 288.15, "EN ISO 12185"),
        SpecLimit("sulfur", None, 10.0 * 1e-4, None, "EN ISO 20846", "10 mg/kg"),
        SpecLimit("benzene", None, 1.0, None, "EN 238", "vol%", "volume"),
        SpecLimit("aromatics", None, 35.0, None, "EN ISO 22854", "vol%", "volume"),
        SpecLimit("olefins", None, 18.0, None, "EN ISO 22854", "vol%", "volume"),
        SpecLimit("oxygen", None, 2.7, None, "EN ISO 22854", "E5 grade"),
        SpecLimit("rvp", 45.0, 60.0, None, "EN 13016-1 (DVPE)"),
        SpecLimit("e70", 20.0, 48.0, None, "EN ISO 3405"),
        SpecLimit("e100", 46.0, 71.0, None, "EN ISO 3405"),
        SpecLimit("e150", 75.0, None, None, "EN ISO 3405"),
        SpecLimit("d86_fbp", None, _c(210.0), None, "EN ISO 3405"),
    ), "EN 228"),
    Specification("jet_a1", "Aviation turbine fuel Jet A-1 (ASTM D1655 / DEF STAN 91-091, selected limits)", (
        SpecLimit("density", 775.0, 840.0, 288.15, "ASTM D4052"),
        SpecLimit("flash_point", _c(38.0), None, None, "ASTM D56 / IP 170"),
        SpecLimit("freeze_point", None, _c(-47.0), None, "ASTM D5972"),
        SpecLimit("sulfur", None, 0.30, None, "ASTM D2622"),
        SpecLimit("mercaptan_sulfur", None, 30.0, None, "ASTM D3227", "0.0030 wt%"),
        SpecLimit("aromatics", None, 25.0, None, "ASTM D1319", "vol%", "volume"),
        SpecLimit("kinematic_viscosity", None, 8.0, 253.15, "ASTM D445", "at -20 °C"),
        SpecLimit("smoke_point", 25.0, None, None, "ASTM D1322", "or >= 18 mm with naphthalenes <= 3 vol%"),
        SpecLimit("d86_t10", None, _c(205.0), None, "ASTM D86"),
        SpecLimit("d86_fbp", None, _c(300.0), None, "ASTM D86"),
    ), "ASTM D1655 / DEF STAN 91-091"),
    Specification("iso8217_rmg380", "Residual marine fuel RMG 380 (ISO 8217:2017, selected limits, 0.50 % S cap)", (
        SpecLimit("kinematic_viscosity", None, 380.0, 323.15, "ISO 3104", "at 50 °C"),
        SpecLimit("density", None, 991.0, 288.15, "ISO 3675 / ISO 12185"),
        SpecLimit("sulfur", None, 0.50, None, "ISO 8754", "MARPOL Annex VI global cap"),
        SpecLimit("flash_point", _c(60.0), None, None, "ISO 2719"),
        SpecLimit("pour_point", None, _c(30.0), None, "ISO 3016"),
        SpecLimit("micro_carbon_residue", None, 18.0, None, "ISO 10370"),
        SpecLimit("ash_content", None, 0.100, None, "ISO 6245"),
        SpecLimit("water_content", None, 0.50, None, "ISO 3733", "vol%", "volume"),
        SpecLimit("vanadium", None, 350.0, None, "IP 501"),
        SpecLimit("sodium", None, 100.0, None, "IP 501"),
        SpecLimit("tan", None, 2.5, None, "ASTM D664"),
        SpecLimit("sediment", None, 0.10, None, "ISO 10307-2"),
    ), "ISO 8217:2017"),
]}
