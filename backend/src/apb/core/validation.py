"""Physical-validity and consistency checks.

These functions are the engine's safety net: they detect non-physical inputs
and results (negative density or flow, impossible yields, element imbalance,
flash point above autoignition temperature, ...). They never raise; they
return :class:`~apb.core.errors.Issue` lists so callers decide how to react.

Severity policy
---------------
* ``CRITICAL`` - a physical impossibility that invalidates the calculation
  (negative flow, fractions < 0, NaN, flash point >= autoignition, ...).
* ``ERROR`` - outside hard physical limits, or balance closure failure.
* ``WARNING`` - implausible but possible, or loose inconsistency.

This module is required to keep 100 % line and branch test coverage.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from apb.core.errors import Issue, Severity, critical, error, warning

WATER_DENSITY_60F = 999.016  # kg/m3, water at 60 °F (15.556 °C), IAPWS-95; basis of SG 60/60 °F


def is_finite_number(x: object) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def check_finite(label: str, value: object) -> list[Issue]:
    if not is_finite_number(value):
        return [critical("VALUE.NOT_FINITE", f"{label}: value {value!r} is not a finite number", label=label)]
    return []


def check_property_value(definition: object, value: float, *, label: str | None = None) -> list[Issue]:
    """Check a canonical-unit value against a PropertyDefinition's hard and typical limits."""
    name = label or getattr(definition, "name", "value")
    issues = check_finite(name, value)
    if issues:
        return issues
    msg = definition.check_hard_limits(value)  # type: ignore[attr-defined]
    if msg:
        return [error("PROPERTY.NON_PHYSICAL", msg, property=getattr(definition, "id", None), value=value)]
    if not definition.is_typical(value):  # type: ignore[attr-defined]
        return [warning(
            "PROPERTY.ATYPICAL",
            f"{name} = {value:g} {definition.canonical_unit} is outside the typical range "  # type: ignore[attr-defined]
            f"[{definition.typical_min}, {definition.typical_max}]; please verify",  # type: ignore[attr-defined]
            property=getattr(definition, "id", None), value=value,
        )]
    return []


def check_fractions(fractions: Sequence[float], *, label: str = "fractions", expected_sum: float = 1.0,
                    rel_tol: float = 1e-6) -> list[Issue]:
    """Fractions must be finite, non-negative and sum to ``expected_sum``."""
    issues: list[Issue] = []
    if len(fractions) == 0:
        return [critical("FRACTIONS.EMPTY", f"{label}: no fractions given")]
    for i, f in enumerate(fractions):
        if not is_finite_number(f):
            issues.append(critical("FRACTIONS.NOT_FINITE", f"{label}[{i}] = {f!r} is not finite", index=i))
        elif f < 0:
            issues.append(critical("FRACTIONS.NEGATIVE", f"{label}[{i}] = {f:g} is negative", index=i))
    if issues:
        return issues
    total = math.fsum(fractions)
    if abs(total - expected_sum) > rel_tol * max(abs(expected_sum), 1e-300):
        issues.append(error("FRACTIONS.SUM", f"{label} sum to {total:.10g}, expected {expected_sum:g}",
                            total=total, expected=expected_sum))
    return issues


def check_flow(label: str, value: float) -> list[Issue]:
    """Flows and amounts must be finite and non-negative."""
    issues = check_finite(label, value)
    if issues:
        return issues
    if value < 0:
        return [critical("FLOW.NEGATIVE", f"{label}: negative flow/amount {value:g} is non-physical", label=label)]
    return []


def check_yields(yields_pct: Sequence[float], *, label: str = "yields", must_close: bool = False,
                 tol_pct: float = 0.5) -> list[Issue]:
    """Yields (in %) must lie in [0, 100] and their sum must not exceed 100 %.

    With ``must_close`` the sum must equal 100 % within ``tol_pct``.
    """
    issues: list[Issue] = []
    for i, y in enumerate(yields_pct):
        if not is_finite_number(y):
            issues.append(critical("YIELD.NOT_FINITE", f"{label}[{i}] = {y!r} is not finite", index=i))
        elif y < -1e-9 or y > 100.0 + 1e-9:
            issues.append(critical("YIELD.OUT_OF_RANGE", f"{label}[{i}] = {y:g} % is impossible", index=i))
    if issues:
        return issues
    total = math.fsum(yields_pct)
    if total > 100.0 + tol_pct:
        issues.append(critical("YIELD.SUM_EXCEEDS", f"{label} sum to {total:.4g} % (> 100 %)", total=total))
    elif must_close and abs(total - 100.0) > tol_pct:
        issues.append(error("YIELD.NOT_CLOSED", f"{label} sum to {total:.4g} %, expected 100 %", total=total))
    return issues


def balance_closure(total_in: float, total_out: float) -> float | None:
    """Closure = out / in x 100 %; ``None`` when nothing enters."""
    if total_in == 0:
        return None
    return 100.0 * total_out / total_in


def check_balance(label: str, total_in: float, total_out: float, *, rel_tol: float = 0.005,
                  abs_tol: float = 1e-9) -> list[Issue]:
    """Check a conservation balance (mass, element, energy): |in - out| <= tolerance."""
    issues = check_finite(f"{label} in", total_in) + check_finite(f"{label} out", total_out)
    if issues:
        return issues
    imbalance = total_in - total_out
    scale = max(abs(total_in), abs(total_out))
    if abs(imbalance) > max(rel_tol * scale, abs_tol):
        closure = balance_closure(total_in, total_out)
        closure_txt = "n/a" if closure is None else f"{closure:.3f} %"
        return [error("BALANCE.NOT_CLOSED",
                      f"{label}: in = {total_in:.6g}, out = {total_out:.6g}, imbalance = {imbalance:.4g} "
                      f"(closure {closure_txt}, tolerance {rel_tol * 100:g} %)",
                      label=label, imbalance=imbalance, closure=closure)]
    return []


def check_element_balance(elements_in: Mapping[str, float], elements_out: Mapping[str, float], *,
                          rel_tol: float = 1e-9, abs_tol: float = 1e-12, label: str = "element") -> list[Issue]:
    """Every element must be conserved (reactions create/destroy no atoms)."""
    issues: list[Issue] = []
    for el in sorted(set(elements_in) | set(elements_out)):
        a, b = elements_in.get(el, 0.0), elements_out.get(el, 0.0)
        if abs(a - b) > max(rel_tol * max(abs(a), abs(b)), abs_tol):
            issues.append(critical("BALANCE.ELEMENT", f"{label} balance violated for {el}: in {a:.10g}, out {b:.10g}",
                                   element=el, inflow=a, outflow=b))
    return issues


def check_monotonic(values: Sequence[float], *, label: str, strict: bool = False) -> list[Issue]:
    """Values must be (strictly) non-decreasing, e.g. distillation temperatures vs % distilled."""
    for i in range(1, len(values)):
        a, b = values[i - 1], values[i]
        if (strict and b <= a) or (not strict and b < a):
            rel = "strictly increasing" if strict else "non-decreasing"
            return [error("DATA.NOT_MONOTONIC", f"{label} must be {rel}: element {i} ({b:g}) after ({a:g})",
                          index=i)]
    return []


def _get(props: Mapping[str, float | None], key: str) -> float | None:
    v = props.get(key)
    return v if is_finite_number(v) else None


def check_property_consistency(props: Mapping[str, float | None]) -> list[Issue]:
    """Cross-property consistency checks on canonical-unit values of ONE material.

    Temperatures are in K; density kg/m3 at 15 °C; composition in wt% or vol%.
    """
    issues: list[Issue] = []
    fp, fire, ait = _get(props, "flash_point"), _get(props, "fire_point"), _get(props, "autoignition_temperature")
    if fp is not None and ait is not None and fp >= ait:
        issues.append(critical("CONSISTENCY.FLASH_AIT",
                               f"flash point ({fp - 273.15:.1f} °C) >= autoignition temperature "
                               f"({ait - 273.15:.1f} °C) is impossible"))
    if fp is not None and fire is not None and fire < fp:
        issues.append(critical("CONSISTENCY.FIRE_FLASH",
                               f"fire point ({fire - 273.15:.1f} °C) below flash point ({fp - 273.15:.1f} °C) "
                               "is impossible"))
    fbp = _get(props, "d86_fbp")
    if fp is not None and fbp is not None and fp >= fbp:
        issues.append(critical("CONSISTENCY.FLASH_FBP",
                               f"flash point ({fp - 273.15:.1f} °C) >= final boiling point "
                               f"({fbp - 273.15:.1f} °C) is impossible"))
    tb = _get(props, "normal_boiling_point")
    if fp is not None and tb is not None and fp >= tb:
        issues.append(critical("CONSISTENCY.FLASH_TB",
                               f"flash point ({fp - 273.15:.1f} °C) >= normal boiling point "
                               f"({tb - 273.15:.1f} °C) is impossible for a single component"))
    pp, cp = _get(props, "pour_point"), _get(props, "cloud_point")
    if pp is not None and cp is not None and pp > cp + 3.0:
        issues.append(warning("CONSISTENCY.POUR_CLOUD",
                              f"pour point ({pp - 273.15:.1f} °C) is more than 3 K above cloud point "
                              f"({cp - 273.15:.1f} °C); check the data"))
    lfl, ufl = _get(props, "lower_flammability_limit"), _get(props, "upper_flammability_limit")
    if lfl is not None and ufl is not None and lfl >= ufl:
        issues.append(critical("CONSISTENCY.LFL_UFL", f"LFL ({lfl:g} vol%) >= UFL ({ufl:g} vol%) is impossible"))
    hhv, lhv = _get(props, "hhv"), _get(props, "lhv")
    if hhv is not None and lhv is not None and lhv > hhv:
        issues.append(critical("CONSISTENCY.LHV_HHV", f"LHV ({lhv:g}) > HHV ({hhv:g}) is impossible"))
    ron, mon = _get(props, "ron"), _get(props, "mon")
    if ron is not None and mon is not None and mon > ron + 1.0:
        issues.append(warning("CONSISTENCY.MON_RON",
                              f"MON ({mon:g}) exceeds RON ({ron:g}); negative sensitivity is unusual"))

    rho, sg, api = _get(props, "density"), _get(props, "specific_gravity"), _get(props, "api_gravity")
    if rho is not None and sg is not None:
        rel = abs(rho / (sg * WATER_DENSITY_60F) - 1.0)
        if rel > 0.005:
            issues.append(warning("CONSISTENCY.DENSITY_SG",
                                  f"density ({rho:g} kg/m3) and SG ({sg:g}) disagree by {rel * 100:.2f} %"))
    if sg is not None and api is not None:
        api_calc = 141.5 / sg - 131.5
        if abs(api_calc - api) > 0.2:
            issues.append(warning("CONSISTENCY.API_SG",
                                  f"API ({api:g}) inconsistent with SG ({sg:g}) -> API {api_calc:.2f}"))

    elements = [_get(props, k) for k in ("carbon", "hydrogen", "nitrogen", "sulfur", "oxygen")]
    known = [e for e in elements if e is not None]
    if known and math.fsum(known) > 100.5:
        issues.append(critical("CONSISTENCY.ELEMENT_SUM",
                               f"sum of C, H, N, S, O = {math.fsum(known):.3f} wt% exceeds 100 %"))
    sara = [_get(props, k) for k in ("saturates", "sara_aromatics", "resins", "asphaltenes")]
    sara_known = [s for s in sara if s is not None]
    if len(sara_known) == 4 and abs(math.fsum(sara_known) - 100.0) > 3.0:
        issues.append(warning("CONSISTENCY.SARA_SUM", f"SARA fractions sum to {math.fsum(sara_known):.2f} wt%"))
    pona = [_get(props, k) for k in ("paraffins", "olefins", "naphthenes", "aromatics")]
    pona_known = [p for p in pona if p is not None]
    if pona_known and math.fsum(pona_known) > 100.5:
        issues.append(critical("CONSISTENCY.PONA_SUM",
                               f"P+O+N+A = {math.fsum(pona_known):.3f} % exceeds 100 %"))

    d86_keys = ["d86_ibp", "d86_t10", "d86_t50", "d86_t90", "d86_t95", "d86_fbp"]
    d86 = [(k, _get(props, k)) for k in d86_keys]
    d86_known = [(k, v) for k, v in d86 if v is not None]
    for (k1, v1), (k2, v2) in zip(d86_known, d86_known[1:], strict=False):
        if v2 < v1:  # type: ignore[operator]
            issues.append(critical("CONSISTENCY.D86_ORDER", f"{k2} ({v2:g} K) is below {k1} ({v1:g} K)"))
    e_keys = ["e70", "e100", "e150", "e250", "e350"]
    e_known = [(k, _get(props, k)) for k in e_keys if _get(props, k) is not None]
    for (k1, v1), (k2, v2) in zip(e_known, e_known[1:], strict=False):
        if v2 < v1:  # type: ignore[operator]
            issues.append(critical("CONSISTENCY.EVAP_ORDER", f"{k2} ({v2:g} %) is below {k1} ({v1:g} %)"))
    return issues


def worst(issues: Sequence[Issue]) -> Severity | None:
    if not issues:
        return None
    return max((i.severity for i in issues), key=lambda s: s.rank)


def has_blocking(issues: Sequence[Issue]) -> bool:
    """True if any issue is ERROR or CRITICAL."""
    return any(i.severity in (Severity.ERROR, Severity.CRITICAL) for i in issues)
