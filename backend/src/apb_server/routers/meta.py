"""Reference data: properties, units, rules, specifications, components, samples."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from apb import ENGINE_VERSION
from apb.blending.specs import BUILTIN_SPECS
from apb.core.units import DIMENSIONS, convert, convert_difference, parse_unit
from apb.distillation.cuts import CUT_PRESETS
from apb.samples import raw_samples
from apb_server.deps import AppState, state
from apb_server.schemas import ConvertUnitRequest

router = APIRouter(tags=["reference"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "engine_version": ENGINE_VERSION}


@router.get("/meta")
def meta(st: AppState = Depends(state)) -> dict[str, Any]:
    return {"engine_version": ENGINE_VERSION, "properties": len(st.registry), "rules": len(st.engine.rules.all()),
            "components": len(st.components.all()), "specifications": len(BUILTIN_SPECS),
            "reactions": len(st.env.reactions), "catalog_materials": len(st.env.catalog),
            "estimators": len(st.env.correlations.all()), "plugins": st.env.plugins}


@router.get("/properties")
def properties(st: AppState = Depends(state)) -> list[dict[str, Any]]:
    return [d.to_dict() for d in st.registry]


@router.get("/units")
def units() -> dict[str, Any]:
    """Dimensions with their units and linear conversion data (value_ref = value*factor + offset)."""
    out = {}
    for name, d in DIMENSIONS.items():
        ref = parse_unit(d.reference_unit)
        items = []
        for u in d.units:
            pu = parse_unit(u)
            factor = pu.factor / ref.factor
            offset = (pu.offset - ref.offset) / ref.factor
            items.append({"unit": u, "factor": factor, "offset": offset})
        out[name] = {"reference_unit": d.reference_unit, "units": items}
    return out


@router.post("/units/convert")
def convert_unit(req: ConvertUnitRequest) -> dict[str, Any]:
    fn = convert_difference if req.difference else convert
    return {"value": fn(req.value, req.from_unit, req.to_unit), "unit": req.to_unit}


@router.get("/rules")
def rules(st: AppState = Depends(state)) -> list[dict[str, Any]]:
    return [r.to_dict() for r in st.engine.rules.all()]


@router.get("/specs")
def specs(st: AppState = Depends(state)) -> list[dict[str, Any]]:
    return [s.to_dict(st.registry) for s in BUILTIN_SPECS.values()]


@router.get("/components")
def components(st: AppState = Depends(state)) -> list[dict[str, Any]]:
    return [{"id": c.id, "name": c.name, "formula": c.formula, "cas": c.cas, "mw": c.mw, "tc": c.tc, "pc": c.pc,
             "omega": c.omega, "tb": c.tb, "phase_stp": c.phase_stp, "hf_ig_298": c.hf, "gf_ig_298": c.gf,
             "hhv": c.hhv, "lhv": c.lhv, "liquid_density_15c": c.liquid_density_15c} for c in st.components.all()]


@router.get("/components/{component_id}")
def component(component_id: str, st: AppState = Depends(state)) -> dict[str, Any]:
    return st.components.get(component_id).to_dict()


@router.get("/reactions/library")
def reaction_library(st: AppState = Depends(state)) -> list[dict[str, str]]:
    return [{"id": r.id, "name": r.name, "category": r.category, "equation": r.equation, "notes": r.notes}
            for r in st.env.reactions]


@router.get("/cut-presets")
def cut_presets() -> dict[str, list[dict[str, Any]]]:
    return {k: [{"name": n, "start_c": a, "end_c": b} for n, a, b in v] for k, v in CUT_PRESETS.items()}


@router.get("/samples")
def samples() -> dict[str, Any]:
    return raw_samples()
