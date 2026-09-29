"""Pseudo-components from an assay or a distillation curve.

The material's TBP curve (any supported curve type, converted) is characterised into narrow slices (see
:mod:`apb.distillation.characterization`); the slices are lumped into pseudo-components by boiling range,
either at given cut points or into ``n`` equal-temperature intervals. Each pseudo-component becomes a catalog
entry with the properties a process simulator needs - characteristic boiling point (MeABP), SG, molecular
weight, critical temperature and pressure, acentric factor, Watson K - plus every property blended for the
cut (sulfur, density, viscosity, ... where the assay has distribution data). All values are labelled
``correlated`` with the method in their source, and the entry records its parent material and range.
"""

from __future__ import annotations

from apb.blending.engine import BlendEngine
from apb.catalog.entry import CatalogEntry
from apb.core.errors import ValidationError
from apb.core.provenance import Confidence, DataQuality, Source
from apb.distillation.conversions import to_tbp
from apb.distillation.curves import CURVE_PREFERENCE
from apb.distillation.cuts import CutSpec, analyze_cuts
from apb.models.material import Material, MaterialCategory, make_value
from apb.properties.registry import PropertyRegistry

_PSEUDO_PROPS = (("meabp_K", "normal_boiling_point", "K", 0.02, "mean average boiling point of the slices"),
                 ("sg", "specific_gravity", "-", 0.01, "slice SG (assay curve or constant Watson K)"),
                 ("mw", "molecular_weight", "g/mol", 0.05, "Riazi-Daubert (1987)"),
                 ("tc_K", "critical_temperature", "K", 0.01, "Kesler-Lee (1976)"),
                 ("omega", "acentric_factor", "-", 0.05, "Kesler-Lee (1976)"),
                 ("kw", "watson_k", "-", 0.01, "Watson K from MeABP and SG"))


def pseudo_components(material: Material, registry: PropertyRegistry, engine: BlendEngine | None = None, *,
                      cut_points_c: list[float] | None = None, n: int = 8, prefix: str | None = None,
                      step_k: float = 5.0) -> list[CatalogEntry]:
    src = material.curve(*CURVE_PREFERENCE)
    if src is None:
        raise ValidationError(f"{material.name}: a distillation curve is required to generate pseudo-components",
                              code="PSEUDO.NO_CURVE")
    if cut_points_c:
        pts = sorted(set(cut_points_c))
    else:
        if not 2 <= n <= 50:
            raise ValidationError("number of pseudo-components must be 2-50")
        tbp, _ = to_tbp(src)
        lo, hi = tbp.temperature_at(1.0) - 273.15, tbp.temperature_at(99.0) - 273.15
        width = (hi - lo) / n
        pts = [round(lo + width * i, 1) for i in range(1, n)]
    bounds = [None, *pts, None]
    specs = [CutSpec.from_celsius(f"PC{i + 1}", bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]
    analysis = analyze_cuts(material, specs, engine, step_k=step_k)
    base = prefix or f"{material.id}-pc"
    out: list[CatalogEntry] = []
    for i, cut in enumerate(analysis.cuts):
        if cut.yield_vol <= 0:
            continue
        pc = cut.pseudo_component
        t_lo, t_hi = cut.t_start - 273.15, cut.t_end - 273.15
        label = (f"{t_lo:.0f}+ °C" if cut.open_end else f"IBP-{t_hi:.0f} °C" if cut.open_start
                 else f"{t_lo:.0f}-{t_hi:.0f} °C")
        m = cut.material
        m.id = f"{base}{i + 1}"
        m.name = f"{material.name} - pseudo-component {i + 1} ({label})"
        m.category = MaterialCategory.PSEUDO_COMPONENT
        m.description = (f"Pseudo-component {i + 1} of {material.name}: TBP {label}, "
                         f"{cut.yield_vol:.2f} vol% / {cut.yield_mass:.2f} wt% of the parent.")
        m.tags = ("pseudo-component", f"from:{material.id}")
        m.metadata = {"parent": material.id, "t_start_c": t_lo, "t_end_c": t_hi, "yield_vol": cut.yield_vol,
                      "yield_mass": cut.yield_mass}
        src_ = Source("correlation", reference=f"characterisation of {material.name}", method="APB slices")
        for key, pid, unit, rel, how in _PSEUDO_PROPS:
            v = pc.get(key)
            if v is None or m.properties.has(pid):
                continue
            pv, _ = make_value(registry, pid, float(v), unit, quality=DataQuality.CORRELATED,
                               confidence=Confidence.MEDIUM, uncertainty=abs(float(v)) * rel,
                               source=Source(src_.kind, reference=f"{src_.reference}: {how}", method=src_.method))
            m.properties.add(pv)
        if pc.get("pc_Pa") is not None and not m.properties.has("critical_pressure"):
            pv, _ = make_value(registry, "critical_pressure", pc["pc_Pa"] / 1000.0, "kPa",
                               quality=DataQuality.CORRELATED, confidence=Confidence.MEDIUM,
                               uncertainty=pc["pc_Pa"] / 1000.0 * 0.05,
                               source=Source("correlation", reference=f"{src_.reference}: Kesler-Lee (1976)",
                                             method=src_.method))
            m.properties.add(pv)
        out.append(CatalogEntry(m, "assay", "pseudo_component", None, (), None, None, (), False,
                                f"Generated from {material.name}; ideal sharp cuts.",
                                (f"parent material {material.id}",), "", 1, list(cut.issues)))
    return out
