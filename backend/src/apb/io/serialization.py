"""Material <-> JSON-compatible dict (the canonical exchange format).

The format stores what the user entered (value + unit + provenance) so that a
round trip reproduces exactly the same canonical values.

```json
{"id": "ulsd", "name": "ULSD", "category": "blendstock", "phase": "liquid", "stream_role": "blend_component",
 "properties": [{"property": "density", "value": 835, "unit": "kg/m3", "temperature": 15,
                 "temperature_unit": "degC", "quality": "measured", "uncertainty": 0.5,
                 "source": {"kind": "lab", "method": "ASTM D4052", "reference": "LIMS 12345"}}],
 "distillation": [{"type": "D86", "basis": "volume", "unit": "degC", "points": [[0, 180], [50, 275]]}],
 "property_curves": [{"property": "sulfur", "basis": "volume", "unit": "wt%", "points": [[5, 0.01]]}]}
```
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

from apb.core.errors import Issue, ValidationError
from apb.core.provenance import Confidence, DataQuality, Source
from apb.core.units import convert
from apb.distillation.curves import CurveBasis, DistillationCurve
from apb.models.material import Material, MaterialCategory, Phase, PropertyCurve, StreamRole, make_value
from apb.properties.registry import PropertyRegistry

MAX_PROPERTIES = 2000
MAX_POINTS = 500


def _src(d: dict[str, Any] | None) -> Source:
    if not d:
        return Source()
    return Source(str(d.get("kind", "user"))[:32], _s(d.get("reference")), _s(d.get("method")), _s(d.get("detail")))


def _s(v: Any, n: int = 256) -> str | None:
    return None if v is None else str(v)[:n]


def material_from_dict(d: dict[str, Any], registry: PropertyRegistry) -> tuple[Material, list[Issue]]:
    issues: list[Issue] = []
    try:
        m = Material(str(d["id"]), str(d.get("name") or d["id"]),
                     MaterialCategory(d.get("category", "mixture")), Phase(d.get("phase", "liquid")),
                     stream_role=StreamRole(d.get("stream_role", "unspecified")),
                     component_id=_s(d.get("component_id")), description=_s(d.get("description"), 2000) or "",
                     tags=tuple(str(t)[:64] for t in d.get("tags", [])[:50]),
                     metadata={k: v for k, v in (d.get("metadata") or {}).items() if isinstance(k, str)})
    except KeyError as exc:
        raise ValidationError(f"material is missing required field {exc}") from None
    except ValueError as exc:
        raise ValidationError(f"material '{d.get('id')}': {exc}") from None
    props = d.get("properties", [])
    if len(props) > MAX_PROPERTIES:
        raise ValidationError(f"too many property values (max {MAX_PROPERTIES})")
    for p in props:
        try:
            pv, iss = make_value(
                registry, str(p["property"]), float(p["value"]), p.get("unit"),
                quality=p.get("quality", "measured"), confidence=p.get("confidence"),
                uncertainty=None if p.get("uncertainty") is None else float(p["uncertainty"]),
                uncertainty_unit=p.get("uncertainty_unit"),
                uncertainty_is_relative=bool(p.get("uncertainty_is_relative", False)),
                temperature=None if p.get("temperature") is None else float(p["temperature"]),
                temperature_unit=p.get("temperature_unit", "degC"),
                pressure=None if p.get("pressure") is None else float(p["pressure"]),
                pressure_unit=p.get("pressure_unit", "kPa"), source=_src(p.get("source")), method=_s(p.get("method")))
        except KeyError as exc:
            raise ValidationError(f"material '{m.id}': property entry missing {exc}") from None
        basis = _s(p.get("uncertainty_basis"))
        if basis and pv.uncertainty is not None:
            pv = replace(pv, uncertainty=replace(pv.uncertainty, basis=basis[:500]))
        m.properties.add(pv)
        issues.extend(iss)
    for c in d.get("distillation", []):
        pts = c.get("points", [])
        if len(pts) > MAX_POINTS:
            raise ValidationError("too many distillation points")
        curve = DistillationCurve.from_points(
            c["type"], [(float(a), float(b)) for a, b in pts], unit=c.get("unit", "degC"), basis=c.get("basis"),
            pressure=c.get("pressure"), pressure_unit=c.get("pressure_unit", "mmHg"),
            quality=DataQuality(c.get("quality", "measured")), source=_src(c.get("source")), label=m.name,
            supported_range=c.get("supported_range"))
        m.distillation.append(curve)
        issues.extend(curve.validate())
    comp = d.get("composition")
    if comp:
        m.composition, m.composition_basis = _composition(comp, d.get("composition_basis", "mole"), m.id)
    for c in d.get("property_curves", []):
        defn = registry.resolve(c["property"])
        unit = c.get("unit") or defn.canonical_unit
        canon_unit = defn.canonical_unit_for(unit)
        pts = sorted((float(a), convert(float(b), unit, canon_unit)) for a, b in c.get("points", []))
        t = c.get("temperature")
        pc = PropertyCurve(defn.id, CurveBasis(c.get("basis", "volume")), tuple(p for p, _ in pts),
                           tuple(v for _, v in pts), canon_unit,
                           None if t is None else convert(float(t), c.get("temperature_unit", "degC"), "K"),
                           DataQuality(c.get("quality", "measured")), _src(c.get("source")))
        v = pc.validate()
        if v:
            raise ValidationError(v[0].message)
        m.property_curves.append(pc)
    return m, issues


def _composition(comp: Any, basis: Any, mid: str) -> tuple[dict[str, float], str]:
    """Validate a composition given as {component: percent} or [{component, amount}] on one basis."""
    if basis not in ("mass", "volume", "mole"):
        raise ValidationError(f"material '{mid}': composition_basis must be mass, volume or mole")
    items = comp.items() if isinstance(comp, dict) else [(c.get("component"), c.get("amount")) for c in comp]
    out: dict[str, float] = {}
    for name, amount in items:
        key = _s(name)
        if not key or len(key) > 128:
            raise ValidationError(f"material '{mid}': composition entries need a component id (1-128 chars)")
        try:
            v = float(amount)
        except (TypeError, ValueError):
            raise ValidationError(f"material '{mid}': composition amount for '{key}' is not a number") from None
        if not math.isfinite(v) or v < 0:
            raise ValidationError(f"material '{mid}': composition amount for '{key}' must be >= 0")
        out[key] = out.get(key, 0.0) + v
    total = math.fsum(out.values())
    if total > 100.0 + 0.5:
        raise ValidationError(f"material '{mid}': composition sums to {total:.4g} % (> 100 %)",
                              code="MATERIAL.COMPOSITION_SUM")
    return out, basis


def material_to_dict(m: Material) -> dict[str, Any]:
    props = []
    for pv in m.properties:
        entry: dict[str, Any] = {
            "property": pv.property_id, "value": pv.entered_value if pv.entered_value is not None else pv.value,
            "unit": pv.entered_unit or pv.unit, "canonical_value": pv.value, "canonical_unit": pv.unit,
            "quality": pv.quality.value, "confidence": pv.confidence.label, "source": pv.source.to_dict(),
            "method": pv.method,
        }
        if pv.conditions.temperature is not None:
            entry["temperature"] = pv.conditions.temperature - 273.15
            entry["temperature_unit"] = "degC"
        if pv.uncertainty is not None and pv.uncertainty.std is not None:
            entry["uncertainty"] = pv.uncertainty.std
            entry["uncertainty_unit"] = "K" if pv.unit == "K" else pv.unit
            entry["uncertainty_basis"] = pv.uncertainty.basis
        props.append(entry)
    return {
        "id": m.id, "name": m.name, "category": m.category.value, "phase": m.phase.value,
        "stream_role": m.stream_role.value, "component_id": m.component_id, "description": m.description,
        "tags": list(m.tags), "metadata": m.metadata, "properties": props,
        "distillation": [{"type": c.curve_type.value, "basis": c.basis.value, "unit": "degC",
                          "points": [[p, t - 273.15] for p, t in zip(c.percents, c.temperatures, strict=True)],
                          "pressure": None if c.pressure is None else c.pressure / 133.322387415,
                          "pressure_unit": "mmHg", "quality": c.quality.value, "source": c.source.to_dict(),
                          **({"supported_range": list(c.supported_range)} if c.supported_range else {})}
                         for c in m.distillation],
        "property_curves": [{"property": pc.property_id, "basis": pc.basis.value, "unit": pc.unit,
                             "points": [[p, v] for p, v in zip(pc.mid_percents, pc.values, strict=True)],
                             "temperature": None if pc.temperature is None else pc.temperature - 273.15,
                             "quality": pc.quality.value, "source": pc.source.to_dict()}
                            for pc in m.property_curves],
        **({"composition": [{"component": k, "amount": v} for k, v in m.composition.items()],
            "composition_basis": m.composition_basis} if m.composition else {}),
    }


def confidence_label(c: Confidence) -> str:
    return c.label
