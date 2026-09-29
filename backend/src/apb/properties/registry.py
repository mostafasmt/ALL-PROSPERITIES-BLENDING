"""Property definitions and the property registry.

A :class:`PropertyDefinition` is the single source of truth for a property:
its dimension and canonical unit, the default and alternative blending rules,
physical (hard) limits, plausible (typical) limits, the reference conditions
it must be reported at, and property-specific blending caveats.

The registry is data-driven and extensible: plugins can register additional
properties at runtime (see :meth:`PropertyRegistry.register`).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from enum import Enum

from apb.core.errors import NotFoundError, UnitError, ValidationError
from apb.core.provenance import Confidence
from apb.core.units import (
    DIMENSIONS,
    MASS_FRACTION,
    MOLE_FRACTION,
    VOLUME_FRACTION,
    check_dimension,
    convert,
    convert_difference,
    parse_unit,
)

COMPOSITION = "composition"  # pseudo-dimension: any of mass/volume/mole fraction
PHASE_SCOPES = ("any", "same_phase", "condensed", "liquid", "gas")
_COMPOSITION_CANONICAL = {MASS_FRACTION: "wt%", VOLUME_FRACTION: "vol%", MOLE_FRACTION: "mol%"}


class PropertyGroup(str, Enum):
    PHYSICAL = "physical"
    VOLATILITY = "volatility"
    DISTILLATION = "distillation"
    COLD_FLOW = "cold_flow"
    SAFETY = "safety"
    THERMAL = "thermal"
    TRANSPORT = "transport"
    HYDROCARBON_TYPES = "hydrocarbon_types"
    ELEMENTAL = "elemental"
    METALS = "metals"
    CONTAMINANTS = "contaminants"
    RESIDUE = "residue"
    FUEL_QUALITY = "fuel_quality"
    STABILITY = "stability"
    COMPATIBILITY = "compatibility"
    THERMODYNAMIC = "thermodynamic"


@dataclass(frozen=True)
class MethodUncertainty:
    """Default intrinsic uncertainty of a blending/estimation method (1-sigma).

    ``kind`` is ``"abs"`` (in the canonical unit; for temperatures a
    difference in K) or ``"rel"`` (fraction of the value).
    """

    kind: str
    value: float
    basis: str = "engineering-judgement default (configurable); not a literature statistic"

    def std(self, value: float) -> float:
        return abs(value) * self.value if self.kind == "rel" else self.value


@dataclass(frozen=True)
class PropertyDefinition:
    id: str
    name: str
    group: PropertyGroup
    dimension: str  # key of DIMENSIONS, or COMPOSITION
    canonical_unit: str
    default_rule: str
    alternative_rules: tuple[str, ...] = ()
    symbol: str = ""
    description: str = ""
    standards: tuple[str, ...] = ()
    hard_min: float | None = None  # physically impossible below (canonical unit)
    hard_max: float | None = None
    min_exclusive: bool = False
    typical_min: float | None = None  # plausibility range for warnings and range-results
    typical_max: float | None = None
    temperature_dependent: bool = False  # value only meaningful with a stated temperature
    reference_temperature: float | None = None  # K, default reporting temperature
    blend_confidence: Confidence = Confidence.HIGH  # confidence of default rule for THIS property
    blend_notes: tuple[str, ...] = ()  # caveats reported with every blended value
    method_uncertainty: MethodUncertainty | None = None
    safety_critical: bool = False
    derived_from: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    display_unit: str | None = None
    # Which blends the default rule is physically meaningful for (checked against component phases):
    #   any        - conserved per mass/mole (elements, metals, heating value, ...): any mix of phases
    #   same_phase - all components in the same phase (all gas, all liquid or all solid), e.g. density
    #   condensed  - liquids and/or solids only (no gas components)
    #   liquid     - liquids only (viscosity, flash/pour/cloud point, RVP, octane, distillation, ...)
    #   gas        - gases only (e.g. gas relative density)
    phase_scope: str = "any"

    @property
    def is_composition(self) -> bool:
        return self.dimension == COMPOSITION

    def canonical_unit_for(self, unit: str) -> str:
        """Canonical unit for a value entered in ``unit`` (validates the dimension)."""
        if self.is_composition:
            u = parse_unit(unit)
            if u.kind not in _COMPOSITION_CANONICAL:
                raise UnitError(
                    f"'{self.name}' is a composition property: give the unit with an explicit basis "
                    f"(wt%, vol%, mol%, mg/kg, ppmv, ...), not '{unit}'",
                    code="UNIT.BASIS_REQUIRED", property=self.id, unit=unit,
                )
            return _COMPOSITION_CANONICAL[u.kind]
        check_dimension(unit, self.dimension)
        return self.canonical_unit

    def to_canonical(self, value: float, unit: str) -> tuple[float, str]:
        target = self.canonical_unit_for(unit)
        return convert(value, unit, target), target

    def difference_to_canonical(self, value: float, unit: str) -> float:
        return convert_difference(value, unit, self.canonical_unit_for(unit))

    def basis_of_unit(self, unit: str) -> str | None:
        """'mass' | 'volume' | 'mole' for fraction units, else None."""
        kind = parse_unit(unit).kind
        return {MASS_FRACTION: "mass", VOLUME_FRACTION: "volume", MOLE_FRACTION: "mole"}.get(kind or "")

    def check_hard_limits(self, value: float) -> str | None:
        """Return a message if ``value`` (canonical) is physically impossible."""
        if self.hard_min is not None and (value < self.hard_min or (self.min_exclusive and value <= self.hard_min)):
            op = ">" if self.min_exclusive else ">="
            return f"{self.name} = {value:g} {self.canonical_unit} is non-physical (must be {op} {self.hard_min:g})"
        # floating-point round-off (e.g. a blended 100 % + 1e-14) is not a physical violation
        if self.hard_max is not None and value > self.hard_max + 1e-9 * max(1.0, abs(self.hard_max)):
            return f"{self.name} = {value:g} {self.canonical_unit} is non-physical (must be <= {self.hard_max:g})"
        return None

    def is_typical(self, value: float) -> bool:
        lo_ok = self.typical_min is None or value >= self.typical_min
        hi_ok = self.typical_max is None or value <= self.typical_max
        return lo_ok and hi_ok

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "symbol": self.symbol,
            "group": self.group.value,
            "dimension": self.dimension,
            "canonical_unit": self.canonical_unit,
            "display_unit": self.display_unit or self.canonical_unit,
            "units": list(DIMENSIONS[self.dimension].units) if self.dimension in DIMENSIONS
            else ["wt%", "vol%", "mol%", "mg/kg", "ppmv", "ppm mol"],
            "default_rule": self.default_rule,
            "alternative_rules": list(self.alternative_rules),
            "description": self.description,
            "standards": list(self.standards),
            "hard_min": self.hard_min,
            "hard_max": self.hard_max,
            "typical_min": self.typical_min,
            "typical_max": self.typical_max,
            "temperature_dependent": self.temperature_dependent,
            "reference_temperature": self.reference_temperature,
            "blend_confidence": self.blend_confidence.label,
            "blend_notes": list(self.blend_notes),
            "safety_critical": self.safety_critical,
            "derived_from": list(self.derived_from),
            "aliases": list(self.aliases),
            "phase_scope": self.phase_scope,
        }


@dataclass
class PropertyRegistry:
    """Registry of property definitions (extensible at runtime)."""

    _defs: dict[str, PropertyDefinition] = field(default_factory=dict)
    _alias_index: dict[str, str] = field(default_factory=dict)

    def register(self, definition: PropertyDefinition, *, replace: bool = False) -> None:
        if definition.id in self._defs and not replace:
            raise ValidationError(f"property '{definition.id}' already registered")
        if definition.dimension != COMPOSITION and definition.dimension not in DIMENSIONS:
            raise ValidationError(f"property '{definition.id}': unknown dimension '{definition.dimension}'")
        if definition.dimension != COMPOSITION:
            check_dimension(definition.canonical_unit, definition.dimension)
        if definition.phase_scope not in PHASE_SCOPES:
            raise ValidationError(f"property '{definition.id}': phase_scope must be one of {', '.join(PHASE_SCOPES)}")
        self._defs[definition.id] = definition
        for key in (definition.id, definition.name, definition.symbol, *definition.aliases):
            if key:
                self._alias_index[_key(key)] = definition.id

    def get(self, prop_id: str) -> PropertyDefinition:
        try:
            return self._defs[prop_id]
        except KeyError:
            raise NotFoundError(f"unknown property '{prop_id}'", code="PROPERTY.UNKNOWN", property=prop_id) from None

    def resolve(self, name_or_alias: str) -> PropertyDefinition:
        """Look up by id, name, symbol or alias (case/whitespace-insensitive)."""
        pid = self._alias_index.get(_key(name_or_alias))
        if pid is None:
            raise NotFoundError(f"unknown property '{name_or_alias}'", code="PROPERTY.UNKNOWN",
                                property=name_or_alias)
        return self._defs[pid]

    def __contains__(self, prop_id: object) -> bool:
        return prop_id in self._defs

    def __iter__(self) -> Iterator[PropertyDefinition]:
        return iter(self._defs.values())

    def __len__(self) -> int:
        return len(self._defs)

    def ids(self) -> list[str]:
        return list(self._defs)

    def by_group(self, group: PropertyGroup) -> list[PropertyDefinition]:
        return [d for d in self._defs.values() if d.group == group]

    def extend(self, defs: Iterable[PropertyDefinition]) -> None:
        for d in defs:
            self.register(d)


def _key(s: str) -> str:
    return "".join(s.lower().split()).replace("_", "").replace("-", "")
