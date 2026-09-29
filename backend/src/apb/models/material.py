"""Materials, streams, property sets and property distribution curves.

A :class:`Material` is anything that can be characterised and blended: a pure
component, a crude oil, an intermediate stream, a product cut, a blend, a gas,
a pseudo-component. It holds:

* a :class:`PropertySet` (multiple values per property are allowed, e.g.
  viscosity at 40 °C and 100 °C, or a measured and an estimated density);
* optional composition (component id -> fraction on a stated basis);
* distillation curves and property distribution curves (assay data);
* its refinery role (feed, product, intermediate, recycle, fuel, ...).
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any

import numpy as np
from scipy.interpolate import PchipInterpolator

from apb.core.errors import Issue, NotFoundError, ValidationError, error, warning
from apb.core.provenance import (
    CalculationTrace,
    Conditions,
    Confidence,
    DataQuality,
    PropertyValue,
    Source,
    Uncertainty,
)
from apb.core.validation import check_property_value
from apb.distillation.curves import CurveBasis, DistillationCurve
from apb.properties.registry import PropertyRegistry

_ID_RE = re.compile(r"^[A-Za-z0-9_.:\-]{1,128}$")


class MaterialCategory(str, Enum):
    PURE_COMPONENT = "pure_component"
    PSEUDO_COMPONENT = "pseudo_component"
    MIXTURE = "mixture"
    CRUDE_OIL = "crude_oil"
    CONDENSATE = "condensate"
    REFINERY_STREAM = "refinery_stream"
    INTERMEDIATE = "intermediate"
    PRODUCT_CUT = "product_cut"
    BLENDSTOCK = "blendstock"
    PRODUCT = "product"
    BLEND = "blend"
    GAS = "gas"
    ADDITIVE = "additive"
    WATER = "water"
    SOLID = "solid"
    UTILITY = "utility"
    CHEMICAL = "chemical"
    CATALYST = "catalyst"


class Phase(str, Enum):
    GAS = "gas"
    LIQUID = "liquid"
    SOLID = "solid"
    MULTIPHASE = "multiphase"
    UNKNOWN = "unknown"


class StreamRole(str, Enum):
    """Where a stream sits in the refinery material flow."""

    FEED = "feed"  # entering the refinery (crude, purchased feedstock, natural gas)
    PRODUCT = "product"  # leaving the refinery for sale
    INTERMEDIATE = "intermediate"  # produced and consumed inside
    RECYCLE = "recycle"
    BLEND_COMPONENT = "blend_component"
    STORED = "stored"
    FUEL = "fuel"  # consumed as refinery fuel
    FLARE = "flare"
    LOSS = "loss"  # evaporative / unaccounted losses
    UTILITY = "utility"  # steam, water, air, nitrogen
    EFFLUENT = "effluent"  # sour water, wastewater, spent caustic
    UNSPECIFIED = "unspecified"


# Product classes for density thermal-expansion referencing (ASTM D1250-80 generalized tables)
_VCF_CLASS_BY_CATEGORY = {
    MaterialCategory.CRUDE_OIL: "crude",
    MaterialCategory.CONDENSATE: "crude",
}


@dataclass
class PropertySet:
    """Collection of property values; a property may have several values (conditions/qualities)."""

    _values: dict[str, list[PropertyValue]] = field(default_factory=dict)

    def add(self, pv: PropertyValue) -> None:
        bucket = self._values.setdefault(pv.property_id, [])
        # Replace a value with identical conditions and quality (update semantics).
        for i, existing in enumerate(bucket):
            if existing.conditions.matches(pv.conditions) and existing.quality == pv.quality:
                bucket[i] = pv
                return
        bucket.append(pv)

    def remove(self, property_id: str) -> None:
        self._values.pop(property_id, None)

    def all(self, property_id: str) -> list[PropertyValue]:
        return list(self._values.get(property_id, []))

    def has(self, property_id: str) -> bool:
        return bool(self._values.get(property_id))

    def ids(self) -> list[str]:
        return [k for k, v in self._values.items() if v]

    def __iter__(self) -> Iterator[PropertyValue]:
        for bucket in self._values.values():
            yield from bucket

    def __len__(self) -> int:
        return sum(len(v) for v in self._values.values())

    def best(self, property_id: str, temperature: float | None = None, t_tol: float = 0.05) -> PropertyValue | None:
        """Best-evidenced value, optionally at a given temperature (K).

        Preference: matching conditions, then data quality (measured first), then confidence.
        """
        cands = self._values.get(property_id, [])
        if temperature is not None:
            cands = [c for c in cands if c.conditions.temperature is not None
                     and abs(c.conditions.temperature - temperature) <= t_tol]
        if not cands:
            return None
        return sorted(cands, key=lambda c: (c.quality.rank, -int(c.confidence)))[0]

    def value(self, property_id: str, temperature: float | None = None) -> float | None:
        pv = self.best(property_id, temperature)
        return None if pv is None else pv.value

    def temperatures(self, property_id: str) -> list[float]:
        return sorted({c.conditions.temperature for c in self._values.get(property_id, [])
                       if c.conditions.temperature is not None})

    def copy(self) -> PropertySet:
        return PropertySet({k: list(v) for k, v in self._values.items()})


@dataclass(frozen=True)
class PropertyCurve:
    """Property distribution across the boiling range (assay data).

    ``mid_percents`` are mid-cut cumulative percents on ``basis`` (vol or mass);
    values are in the property's canonical unit (``unit``).
    """

    property_id: str
    basis: CurveBasis
    mid_percents: tuple[float, ...]
    values: tuple[float, ...]
    unit: str
    temperature: float | None = None  # for temperature-dependent properties (e.g. viscosity at 50 °C)
    quality: DataQuality = DataQuality.MEASURED
    source: Source = field(default_factory=Source)

    def validate(self) -> list[Issue]:
        if len(self.mid_percents) != len(self.values) or len(self.values) < 1:
            return [error("PROPERTY_CURVE.SHAPE", f"{self.property_id}: need matching, non-empty point lists")]
        if any(not 0 <= p <= 100 for p in self.mid_percents):
            return [error("PROPERTY_CURVE.PERCENT", f"{self.property_id}: mid-percents must be within 0-100")]
        pts = list(self.mid_percents)
        if sorted(pts) != pts or len(set(pts)) != len(pts):
            return [error("PROPERTY_CURVE.ORDER", f"{self.property_id}: mid-percents must be strictly increasing")]
        if any(not math.isfinite(v) for v in self.values):
            return [error("PROPERTY_CURVE.VALUE", f"{self.property_id}: non-finite value")]
        return []

    def value_at(self, mid_percent: float, *, log_interp: bool = False) -> tuple[float, bool]:
        """Value at ``mid_percent`` and whether it was extrapolated (flat beyond the data)."""
        p = np.array(self.mid_percents, dtype=float)
        v = np.array(self.values, dtype=float)
        if len(p) == 1:
            return float(v[0]), abs(mid_percent - p[0]) > 1e-9
        extrap = mid_percent < p[0] or mid_percent > p[-1]
        x = min(max(mid_percent, p[0]), p[-1])
        if log_interp and np.all(v > 0):
            return float(np.exp(PchipInterpolator(p, np.log(v))(x))), extrap
        return float(PchipInterpolator(p, v)(x)), extrap


@dataclass
class Material:
    id: str
    name: str
    category: MaterialCategory = MaterialCategory.MIXTURE
    phase: Phase = Phase.LIQUID
    properties: PropertySet = field(default_factory=PropertySet)
    composition: dict[str, float] = field(default_factory=dict)  # component id -> fraction
    composition_basis: str = "mole"  # mass | volume | mole
    distillation: list[DistillationCurve] = field(default_factory=list)
    property_curves: list[PropertyCurve] = field(default_factory=list)
    stream_role: StreamRole = StreamRole.UNSPECIFIED
    component_id: str | None = None  # link to the pure-component database
    description: str = ""
    tags: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    trace: CalculationTrace | None = None  # how this material was produced (blend, cut, reaction...)

    def __post_init__(self) -> None:
        if not _ID_RE.match(self.id):
            raise ValidationError(f"invalid material id '{self.id}' (1-128 chars: letters, digits, _ . : -)")
        if not self.name or len(self.name) > 256:
            raise ValidationError("material name must be 1-256 characters")

    # ------------------------------------------------------------------ convenience
    def value(self, property_id: str, temperature: float | None = None) -> float | None:
        return self.properties.value(property_id, temperature)

    def curve(self, *types: str) -> DistillationCurve | None:
        """First distillation curve of the requested type(s) in order of preference."""
        for t in types:
            for c in self.distillation:
                if c.curve_type.value == t:
                    return c
        return None

    def property_curve(self, property_id: str) -> PropertyCurve | None:
        for pc in self.property_curves:
            if pc.property_id == property_id:
                return pc
        return None

    @property
    def vcf_class(self) -> str:
        return self.metadata.get("vcf_class") or _VCF_CLASS_BY_CATEGORY.get(self.category, "refined")

    def with_properties(self, props: PropertySet) -> Material:
        return replace(self, properties=props)


def make_value(registry: PropertyRegistry, property_id: str, value: float, unit: str | None = None, *,
               quality: DataQuality | str = DataQuality.MEASURED, confidence: Confidence | str | None = None,
               uncertainty: float | None = None, uncertainty_unit: str | None = None,
               uncertainty_is_relative: bool = False, temperature: float | None = None,
               temperature_unit: str = "K", pressure: float | None = None, pressure_unit: str = "Pa",
               source: Source | None = None, method: str | None = None) -> tuple[PropertyValue, list[Issue]]:
    """Create a validated :class:`PropertyValue` from user input in any compatible unit.

    Returns the value and non-blocking issues; raises for non-physical values or unit errors.
    """
    defn = registry.resolve(property_id)
    unit = unit or defn.display_unit or defn.canonical_unit
    q = DataQuality(quality)
    canon, canon_unit = defn.to_canonical(float(value), unit)
    issues = check_property_value(defn, canon)
    blocking = [i for i in issues if i.severity.rank >= 2]
    if blocking:
        raise ValidationError(blocking[0].message, code=blocking[0].code, property=defn.id, value=value, unit=unit)
    unc = None
    if uncertainty is not None:
        if uncertainty < 0 or not math.isfinite(uncertainty):
            raise ValidationError("uncertainty must be a finite, non-negative number")
        if uncertainty_is_relative:
            std = abs(canon) * uncertainty
        else:
            std = defn.difference_to_canonical(uncertainty, uncertainty_unit or unit)
        unc = Uncertainty(std=std, basis="user-supplied standard uncertainty")
    t_k = None
    if temperature is not None:
        from apb.core.units import convert
        t_k = convert(float(temperature), temperature_unit, "K")
    elif defn.reference_temperature is not None and defn.temperature_dependent:
        t_k = defn.reference_temperature
        issues.append(warning("PROPERTY.DEFAULT_TEMPERATURE",
                              f"{defn.name}: no temperature given; assumed {t_k - 273.15:g} °C",
                              property=defn.id))
    p_pa = None
    if pressure is not None:
        from apb.core.units import convert
        p_pa = convert(float(pressure), pressure_unit, "Pa")
    default_conf = {DataQuality.MEASURED: Confidence.HIGH, DataQuality.REFERENCE: Confidence.HIGH,
                    DataQuality.CALCULATED: Confidence.HIGH, DataQuality.CORRELATED: Confidence.MEDIUM,
                    DataQuality.SIMULATED: Confidence.MEDIUM, DataQuality.ESTIMATED: Confidence.LOW,
                    DataQuality.ASSUMED: Confidence.LOW}[q]
    if confidence is None:
        conf = default_conf
    elif isinstance(confidence, Confidence):
        conf = confidence
    else:
        conf = Confidence[str(confidence).upper()]
    pv = PropertyValue(defn.id, canon, canon_unit, q, conf, unc, source or Source(), Conditions(t_k, p_pa), method,
                       entered_value=float(value), entered_unit=unit, issues=tuple(issues))
    return pv, issues


def require(material: Material, property_id: str) -> float:
    v = material.value(property_id)
    if v is None:
        raise NotFoundError(f"material '{material.id}' has no value for '{property_id}'",
                            code="DATA.MISSING", material=material.id, property=property_id)
    return v
