"""Data provenance, quality, confidence, uncertainty and calculation traces.

The engine distinguishes *how* a number was obtained (``DataQuality``) from
*how much it can be trusted* (``Confidence``) and *how large the error could
be* (``Uncertainty``). All three travel with every value.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from enum import Enum, IntEnum
from typing import Any

from apb.core.errors import Issue


class DataQuality(str, Enum):
    """Origin of a value. Ordered from most to least direct evidence."""

    MEASURED = "measured"  # laboratory / plant measurement of this very material
    REFERENCE = "reference"  # critically evaluated literature / database value
    CALCULATED = "calculated"  # rigorous calculation (e.g. exact mixing rule) from other data
    CORRELATED = "correlated"  # empirical correlation
    SIMULATED = "simulated"  # result of a process/thermodynamic model
    ESTIMATED = "estimated"  # engineering estimate, extrapolation, typical value
    ASSUMED = "assumed"  # user assumption / illustrative value

    @property
    def rank(self) -> int:
        """Lower rank = stronger evidence."""
        return _QUALITY_RANK[self]


_QUALITY_RANK = {
    DataQuality.MEASURED: 0,
    DataQuality.REFERENCE: 1,
    DataQuality.CALCULATED: 2,
    DataQuality.CORRELATED: 3,
    DataQuality.SIMULATED: 3,
    DataQuality.ESTIMATED: 4,
    DataQuality.ASSUMED: 5,
}


def weakest_quality(qualities: list[DataQuality]) -> DataQuality:
    """Return the quality with the weakest evidence (highest rank)."""
    if not qualities:
        return DataQuality.ASSUMED
    return max(qualities, key=lambda q: q.rank)


def derived_quality(input_qualities: list[DataQuality], method_quality: DataQuality) -> DataQuality:
    """Quality of a value computed by a method from inputs.

    A result can never be better evidenced than the weakest input, nor better
    than the method itself. Measured/reference inputs through an exact rule
    give ``CALCULATED``.
    """
    candidates = [*input_qualities, method_quality]
    worst = weakest_quality(candidates)
    if worst in (DataQuality.MEASURED, DataQuality.REFERENCE):
        return DataQuality.CALCULATED
    return worst


class Confidence(IntEnum):
    """Engineering confidence in a value. Ordered so that ``min`` is meaningful."""

    UNRELIABLE = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3

    @property
    def label(self) -> str:
        return self.name.lower()


@dataclass(frozen=True)
class Uncertainty:
    """Uncertainty of a value in the same unit as the value.

    ``std`` is the standard (1-sigma) uncertainty. ``low``/``high`` optionally
    give an explicit interval (e.g. from a range calculation or Monte Carlo
    percentiles). ``basis`` documents where the number comes from.
    """

    std: float | None = None
    low: float | None = None
    high: float | None = None
    coverage_factor: float = 2.0  # k used when reporting expanded uncertainty (~95 %)
    basis: str = "unspecified"
    lower_bound: bool = False  # some input uncertainties were unknown: the true uncertainty is larger

    def __post_init__(self) -> None:
        if self.std is not None and (not math.isfinite(self.std) or self.std < 0):
            raise ValueError(f"standard uncertainty must be finite and >= 0, got {self.std}")
        if self.low is not None and self.high is not None and self.low > self.high:
            raise ValueError("uncertainty interval low > high")

    @property
    def expanded(self) -> float | None:
        return None if self.std is None else self.coverage_factor * self.std

    def interval(self, value: float) -> tuple[float, float] | None:
        """Return the reporting interval around ``value``."""
        if self.low is not None and self.high is not None:
            return (self.low, self.high)
        if self.std is not None:
            u = self.coverage_factor * self.std
            return (value - u, value + u)
        return None

    def scaled(self, factor: float, offset: float = 0.0) -> Uncertainty:
        """Return the uncertainty transformed by a linear unit conversion."""
        f = abs(factor)
        low = None if self.low is None else self.low * factor + offset
        high = None if self.high is None else self.high * factor + offset
        if factor < 0 and low is not None and high is not None:
            low, high = high, low
        return replace(self, std=None if self.std is None else self.std * f, low=low, high=high)

    def to_dict(self) -> dict[str, Any]:
        return {
            "std": self.std,
            "expanded": self.expanded,
            "coverage_factor": self.coverage_factor,
            "low": self.low,
            "high": self.high,
            "basis": self.basis,
            "lower_bound": self.lower_bound,
        }


@dataclass(frozen=True)
class Source:
    """Where a value comes from."""

    kind: str = "user"  # user | lab | database | literature | correlation | calculation | import | sample
    reference: str | None = None  # citation or database name
    method: str | None = None  # test method or calculation method id (e.g. "ASTM D4052")
    detail: str | None = None  # free text (lab sample id, file name, row, ...)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "reference": self.reference, "method": self.method, "detail": self.detail}


@dataclass(frozen=True)
class TraceInput:
    """One input that fed a calculation, captured for audit."""

    label: str
    value: float | None
    unit: str | None = None
    quality: DataQuality | None = None
    material_id: str | None = None
    property_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "value": self.value,
            "unit": self.unit,
            "quality": None if self.quality is None else self.quality.value,
            "material_id": self.material_id,
            "property_id": self.property_id,
        }


@dataclass
class CalculationTrace:
    """Audit trail of how a value was produced.

    Traces nest: a blend of blends contains the traces of the inner blends in
    ``children`` so a result can be followed back to the original lab data.
    """

    method_id: str
    method_name: str
    reference: str | None = None
    equation: str | None = None
    inputs: list[TraceInput] = field(default_factory=list)
    parameters: dict[str, Any] = field(default_factory=dict)
    intermediates: dict[str, Any] = field(default_factory=dict)
    children: list[CalculationTrace] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "method_id": self.method_id,
            "method_name": self.method_name,
            "reference": self.reference,
            "equation": self.equation,
            "inputs": [i.to_dict() for i in self.inputs],
            "parameters": _jsonable(self.parameters),
            "intermediates": _jsonable(self.intermediates),
            "children": [c.to_dict() for c in self.children],
        }


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if isinstance(obj, Enum):
        return obj.value
    if hasattr(obj, "item") and callable(obj.item):  # numpy scalar
        return obj.item()
    return obj


@dataclass(frozen=True)
class Conditions:
    """State conditions a property value refers to (SI: K, Pa)."""

    temperature: float | None = None
    pressure: float | None = None

    def matches(self, other: Conditions, t_tol: float = 0.01, p_tol_rel: float = 1e-6) -> bool:
        if (self.temperature is None) != (other.temperature is None):
            return False
        if (self.temperature is not None and other.temperature is not None
                and abs(self.temperature - other.temperature) > t_tol):
            return False
        return not (self.pressure is not None and other.pressure is not None
                    and abs(self.pressure - other.pressure) > p_tol_rel * max(abs(self.pressure), 1.0))

    def to_dict(self) -> dict[str, Any]:
        return {"temperature": self.temperature, "pressure": self.pressure}


@dataclass(frozen=True)
class PropertyValue:
    """A property value in the property's canonical unit, with full provenance.

    ``entered_value``/``entered_unit`` preserve exactly what the user typed so
    that conversions are auditable.
    """

    property_id: str
    value: float
    unit: str
    quality: DataQuality = DataQuality.MEASURED
    confidence: Confidence = Confidence.HIGH
    uncertainty: Uncertainty | None = None
    source: Source = field(default_factory=Source)
    conditions: Conditions = field(default_factory=Conditions)
    method: str | None = None
    assumptions: tuple[str, ...] = ()
    issues: tuple[Issue, ...] = ()
    trace: CalculationTrace | None = None
    entered_value: float | None = None
    entered_unit: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.value, (int, float)) or not math.isfinite(float(self.value)):
            raise ValueError(f"{self.property_id}: value must be a finite number, got {self.value!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "property_id": self.property_id,
            "value": self.value,
            "unit": self.unit,
            "quality": self.quality.value,
            "confidence": self.confidence.label,
            "uncertainty": None if self.uncertainty is None else self.uncertainty.to_dict(),
            "source": self.source.to_dict(),
            "conditions": self.conditions.to_dict(),
            "method": self.method,
            "assumptions": list(self.assumptions),
            "issues": [i.to_dict() for i in self.issues],
            "trace": None if self.trace is None else self.trace.to_dict(),
            "entered_value": self.entered_value,
            "entered_unit": self.entered_unit,
        }
