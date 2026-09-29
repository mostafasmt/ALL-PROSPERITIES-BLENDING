"""Tabular import (CSV / XLSX) and export (CSV / XLSX) with input sanitisation.

Import layouts
--------------
*Long* (one row per value) - columns:
    material_id, material_name, category, phase, property, value, unit, quality, uncertainty,
    temperature, temperature_unit, source, method
*Wide* (one row per material) - columns ``material_id``, ``material_name`` (optional ``category``,
``phase``) and one column per property named ``<property> [<unit>]`` or
``<property>@<T>C [<unit>]`` for temperature-dependent properties, e.g.
``kinematic_viscosity@40C [cSt]``.
Distillation sheet/CSV - columns: material_id, curve_type, basis, percent, temperature, unit.

Export: CSV cells beginning with ``= + - @ \\t \\r`` are prefixed with ``'`` to
prevent formula injection in spreadsheet applications (OWASP CSV injection).
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from typing import Any

from apb.core.errors import Issue, NotFoundError, ValidationError, warning
from apb.io.serialization import material_from_dict
from apb.models.material import Material
from apb.properties.registry import PropertyRegistry

MAX_ROWS = 100_000
MAX_BYTES = 20 * 1024 * 1024
_HEADER = re.compile(r"^\s*([^\[@]+?)\s*(?:@\s*(-?\d+(?:\.\d+)?)\s*C)?\s*(?:\[(.+)\])?\s*$")
_INJECTION = ("=", "+", "-", "@", "\t", "\r")


def _clean(v: Any, n: int = 256) -> str:
    s = "" if v is None else str(v).strip()
    return s[:n]


def read_csv_rows(data: bytes | str) -> list[dict[str, Any]]:
    if isinstance(data, bytes):
        if len(data) > MAX_BYTES:
            raise ValidationError("file too large")
        text = data.decode("utf-8-sig")
    else:
        text = data
    reader = csv.DictReader(io.StringIO(text))
    rows = []
    for i, r in enumerate(reader):
        if i >= MAX_ROWS:
            raise ValidationError(f"too many rows (max {MAX_ROWS})")
        rows.append({(k or "").strip(): v for k, v in r.items()})
    return rows


def read_xlsx_sheets(data: bytes) -> dict[str, list[dict[str, Any]]]:
    if len(data) > MAX_BYTES:
        raise ValidationError("file too large")
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)  # data_only: never evaluate formulas
    out: dict[str, list[dict[str, Any]]] = {}
    for ws in wb.worksheets:
        rows = ws.iter_rows(values_only=True)
        try:
            header = [(_clean(h) if h is not None else "") for h in next(rows)]
        except StopIteration:
            continue
        data_rows = []
        for i, r in enumerate(rows):
            if i >= MAX_ROWS:
                raise ValidationError(f"too many rows in sheet '{ws.title}'")
            if r is None or all(c is None for c in r):
                continue
            data_rows.append({header[j]: r[j] for j in range(min(len(header), len(r))) if header[j]})
        out[ws.title.lower()] = data_rows
    wb.close()
    return out


def _num(v: Any, what: str) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValidationError(f"{what}: '{v}' is not a number") from None


_COMPOSITION_BASES = {"wt%": "mass", "mass%": "mass", "vol%": "volume", "mol%": "mole", "mole%": "mole"}


def _composition_row(doc: dict[str, Any], r: dict[str, Any], i: int) -> None:
    unit = (_clean(r.get("unit")) or "").lower()
    basis = _COMPOSITION_BASES.get(unit)
    if basis is None:
        raise ValidationError(f"row {i}: composition amount unit must be wt%, vol% or mol% (got '{unit or '-'}')",
                              code="IMPORT.COMPOSITION_UNIT")
    if doc.get("composition_basis", basis) != basis:
        raise ValidationError(f"row {i}: composition of '{doc['id']}' mixes {doc['composition_basis']} and {basis} "
                              "bases; give every component on one basis", code="IMPORT.COMPOSITION_BASIS")
    doc["composition_basis"] = basis
    doc.setdefault("composition", []).append({"component": _clean(r.get("component")),
                                              "amount": _num(r["value"], f"row {i}")})


def materials_from_rows(rows: list[dict[str, Any]], registry: PropertyRegistry,
                        distillation_rows: list[dict[str, Any]] | None = None
                        ) -> tuple[list[Material], list[Issue]]:
    """Build materials from long- or wide-format rows (+ optional distillation rows)."""
    if not rows:
        raise ValidationError("no data rows")
    cols = list(rows[0])  # preserve file column order (reproducible import)
    docs: dict[str, dict[str, Any]] = {}
    issues: list[Issue] = []
    if "property" in cols:
        for i, r in enumerate(rows, start=2):
            mid = _clean(r.get("material_id"))
            if not mid:
                raise ValidationError(f"row {i}: material_id is required")
            doc = docs.setdefault(mid, {"id": mid, "name": _clean(r.get("material_name")) or mid,
                                        "category": _clean(r.get("category")) or "mixture",
                                        "phase": _clean(r.get("phase")) or "liquid", "properties": []})
            if r.get("value") in (None, ""):
                continue
            if _clean(r.get("component")):  # composition row: component + amount on a wt%/vol%/mol% basis
                _composition_row(doc, r, i)
                continue
            entry: dict[str, Any] = {"property": _clean(r.get("property")), "value": _num(r["value"], f"row {i}"),
                                     "unit": _clean(r.get("unit")) or None,
                                     "quality": _clean(r.get("quality")) or "measured",
                                     "source": {"kind": _clean(r.get("source_kind")) or "import",
                                                "reference": _clean(r.get("source")) or None,
                                                "detail": f"row {i}"},
                                     "method": _clean(r.get("method")) or None}
            if _clean(r.get("confidence")):
                entry["confidence"] = _clean(r.get("confidence")).lower()
            if r.get("uncertainty") not in (None, ""):
                entry["uncertainty"] = _num(r["uncertainty"], f"row {i} uncertainty")
                entry["uncertainty_unit"] = _clean(r.get("uncertainty_unit")) or None
                entry["uncertainty_basis"] = _clean(r.get("uncertainty_basis")) or None
            if r.get("temperature") not in (None, ""):
                entry["temperature"] = _num(r["temperature"], f"row {i} temperature")
                entry["temperature_unit"] = _clean(r.get("temperature_unit")) or "degC"
            if r.get("pressure") not in (None, ""):
                entry["pressure"] = _num(r["pressure"], f"row {i} pressure")
                entry["pressure_unit"] = _clean(r.get("pressure_unit")) or "kPa"
            doc["properties"].append(entry)
    else:
        if "material_id" not in cols:
            raise ValidationError("wide format requires a 'material_id' column")
        parsed: dict[str, tuple[str, float | None, str | None]] = {}
        for c in cols:
            if c in ("material_id", "material_name", "category", "phase", "stream_role", ""):
                continue
            m = _HEADER.match(c)
            if not m:
                issues.append(warning("IMPORT.COLUMN", f"column '{c}' ignored (use 'property [unit]')"))
                continue
            try:
                registry.resolve(m.group(1))
            except NotFoundError:
                issues.append(warning("IMPORT.COLUMN", f"column '{c}' ignored: unknown property '{m.group(1)}'"))
                continue
            parsed[c] = (m.group(1), None if m.group(2) is None else float(m.group(2)), m.group(3))
        for i, r in enumerate(rows, start=2):
            mid = _clean(r.get("material_id"))
            if not mid:
                raise ValidationError(f"row {i}: material_id is required")
            doc = {"id": mid, "name": _clean(r.get("material_name")) or mid,
                   "category": _clean(r.get("category")) or "mixture", "phase": _clean(r.get("phase")) or "liquid",
                   "stream_role": _clean(r.get("stream_role")) or "unspecified", "properties": []}
            for col, (prop, t, unit) in parsed.items():
                v = r.get(col)
                if v in (None, ""):
                    continue
                entry = {"property": prop, "value": _num(v, f"row {i}, column '{col}'"), "unit": unit,
                         "source": {"kind": "import", "detail": f"row {i}"}}
                if t is not None:
                    entry.update({"temperature": t, "temperature_unit": "degC"})
                doc["properties"].append(entry)
            docs[mid] = doc
    for r in distillation_rows or []:
        mid = _clean(r.get("material_id"))
        if mid not in docs:
            issues.append(warning("IMPORT.ORPHAN_CURVE", f"distillation data for unknown material '{mid}'"))
            continue
        ctype = _clean(r.get("curve_type")) or "TBP"
        curves = docs[mid].setdefault("distillation", [])
        cur = next((c for c in curves if c["type"] == ctype), None)
        if cur is None:
            cur = {"type": ctype, "basis": _clean(r.get("basis")) or None, "unit": _clean(r.get("unit")) or "degC",
                   "points": []}
            curves.append(cur)
        cur["points"].append([_num(r.get("percent"), "percent"), _num(r.get("temperature"), "temperature")])
    materials = []
    for doc in docs.values():
        m, iss = material_from_dict(doc, registry)
        materials.append(m)
        issues.extend(iss)
    return materials, issues


# ---------------------------------------------------------------------------- export
def _safe_cell(v: Any) -> Any:
    if isinstance(v, str) and v.startswith(_INJECTION):
        return "'" + v
    return v


def to_csv(columns: list[str], rows: Iterable[dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([_safe_cell(c) for c in columns])
    for r in rows:
        w.writerow([_safe_cell(r.get(c)) for c in columns])
    return buf.getvalue()


def to_xlsx(sheets: dict[str, tuple[list[str], list[dict[str, Any]]]]) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for name, (columns, rows) in sheets.items():
        ws = wb.create_sheet(re.sub(r"[\[\]:*?/\\]", "_", name)[:31] or "Sheet")
        ws.append([_safe_cell(c) for c in columns])
        for r in rows:
            ws.append([_safe_cell(r.get(c)) for c in columns])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def blend_result_rows(result: Any) -> tuple[list[str], list[dict[str, Any]]]:
    cols = ["property_id", "name", "value", "unit", "temperature_K", "status", "low", "high", "uncertainty_std",
            "quality", "confidence", "rule", "basis", "reference", "warnings"]
    rows = []
    for p in result.properties:
        rows.append({"property_id": p.property_id, "name": p.name, "value": p.value, "unit": p.unit,
                     "temperature_K": p.temperature, "status": p.status, "low": p.low, "high": p.high,
                     "uncertainty_std": None if p.uncertainty is None else p.uncertainty.std,
                     "quality": p.quality.value, "confidence": p.confidence.label, "rule": p.rule_name,
                     "basis": p.basis, "reference": p.reference,
                     "warnings": " | ".join(i.message for i in p.issues if i.severity.rank >= 1)})
    return cols, rows
