"""Calculation endpoints. Material references are resolved into self-contained inputs
before execution so every calculation record is reproducible on its own."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from apb.core.errors import ValidationError
from apb_server.deps import AppState, calcs, projects, state
from apb_server.schemas import (
    BalanceEqRequest,
    BalanceRequest,
    BlendComponentIn,
    BlendRecipeIn,
    BlendRequest,
    ConversionReactorRequest,
    ConvertCurveRequest,
    CutsRequest,
    EquationRequest,
    EquilibriumRequest,
    HDSRequest,
    InterpolateRequest,
    KineticRequest,
    OptimizeRequest,
    PsatRequest,
    StateIn,
)
from apb_server.services.calc_service import CalcService
from apb_server.services.handlers import canonical_spec, limit_to_canonical
from apb_server.services.project_service import ProjectService

router = APIRouter(prefix="/calc", tags=["calculations"])


def _resolve_component(c: BlendComponentIn, pid: str | None, svc: ProjectService, depth: int = 0) -> dict[str, Any]:
    out: dict[str, Any] = {"amount": c.amount, "unit": c.unit}
    if c.recipe is not None:
        out["recipe"] = _resolve_recipe(c.recipe, pid, svc, depth + 1)
    elif c.material is not None:
        out["material"] = c.material.model_dump()
    else:
        out["material"] = svc.resolve(pid, c.material_id)  # type: ignore[arg-type]
    return out


def _resolve_recipe(r: BlendRecipeIn, pid: str | None, svc: ProjectService, depth: int = 0) -> dict[str, Any]:
    if depth > 10:
        raise ValidationError("blend nesting deeper than 10 levels", code="BLEND.DEPTH")
    return {"id": r.id, "name": r.name, "category": r.category,
            "components": [_resolve_component(c, pid, svc, depth) for c in r.components]}


@router.post("/blend")
def blend(req: BlendRequest, calc: CalcService = Depends(calcs), svc: ProjectService = Depends(projects),
          st: AppState = Depends(state)) -> dict[str, Any]:
    payload = {"recipe": _resolve_recipe(req.recipe, req.project_id, svc), "options": req.options.model_dump(),
               "spec": canonical_spec(req.spec_id, req.spec.model_dump() if req.spec else None, st.registry)}
    out = calc.run("blend", payload, req.project_id)
    if req.save_as_material:
        if not req.project_id:
            raise ValidationError("save_as_material requires a project_id")
        mat = out["result"]["material"]
        mat["category"] = "blend"
        mat["description"] = f"Calculated blend (calculation {out['calculation_id']})"
        row, _ = svc.upsert_material(req.project_id, mat, f"saved from calculation {out['calculation_id']}")
        out["saved_material"] = {"key": row.key, "version": row.version}
    return out


@router.post("/optimize")
def optimize(req: OptimizeRequest, calc: CalcService = Depends(calcs), svc: ProjectService = Depends(projects),
             st: AppState = Depends(state)) -> dict[str, Any]:
    comps = []
    for c in req.components:
        if (c.material is None) == (c.material_id is None):
            raise ValidationError("each component needs exactly one of material_id or material")
        mat = c.material.model_dump() if c.material else svc.resolve(req.project_id, c.material_id)  # type: ignore
        comps.append({"material": mat, "cost": c.cost, "min_amount": c.min_amount, "max_amount": c.max_amount})
    limits = [limit_to_canonical(lim.model_dump(), st.registry) for lim in req.constraints]
    if req.spec_id:
        limits += canonical_spec(req.spec_id, None, st.registry)["limits"]  # type: ignore[index]
    if not limits:
        raise ValidationError("at least one constraint (or a spec_id) is required", code="OPT.NO_CONSTRAINTS")
    payload = {"components": comps, "constraints": limits, "basis": req.basis, "total_amount": req.total_amount,
               "name": req.name}
    return calc.run("optimize", payload, req.project_id)


@router.post("/distillation/convert")
def convert_curve(req: ConvertCurveRequest, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("distillation.convert", req.model_dump())


@router.post("/distillation/interpolate")
def interpolate(req: InterpolateRequest, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("distillation.interpolate", req.model_dump())


@router.post("/distillation/cuts")
def cuts(req: CutsRequest, calc: CalcService = Depends(calcs),
         svc: ProjectService = Depends(projects)) -> dict[str, Any]:
    if (req.material is None) == (req.material_id is None):
        raise ValidationError("give exactly one of material_id or material")
    mat = req.material.model_dump() if req.material else svc.resolve(req.project_id, req.material_id)  # type: ignore
    payload = {"material": mat, "cuts": None if req.cuts is None else [c.model_dump() for c in req.cuts],
               "preset": req.preset, "step_k": req.step_k, "d86_method": req.d86_method}
    return calc.run("cuts", payload, req.project_id)


@router.post("/thermo/eos")
def eos(req: StateIn, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("thermo.eos", req.model_dump())


@router.post("/thermo/flash")
def flash(req: StateIn, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("thermo.flash", req.model_dump())


@router.post("/thermo/psat")
def psat(req: PsatRequest, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("thermo.psat", req.model_dump())


@router.post("/reactions/parse")
def reaction_parse(req: EquationRequest, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("reaction.parse", req.model_dump())


@router.post("/reactions/balance")
def reaction_balance(req: BalanceEqRequest, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("reaction.balance", req.model_dump())


@router.post("/reactions/conversion")
def reaction_conversion(req: ConversionReactorRequest, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("reaction.conversion", req.model_dump())


@router.post("/reactions/equilibrium")
def reaction_equilibrium(req: EquilibriumRequest, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("reaction.equilibrium", req.model_dump())


@router.post("/reactions/kinetic")
def reaction_kinetic(req: KineticRequest, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("reaction.kinetic", req.model_dump())


@router.post("/reactions/hds")
def reaction_hds(req: HDSRequest, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return calc.run("reaction.hds", req.model_dump())


@router.post("/balance")
def refinery_balance(req: BalanceRequest, calc: CalcService = Depends(calcs)) -> dict[str, Any]:
    payload = req.model_dump(exclude={"project_id"})
    return calc.run("balance", payload, req.project_id)
