"""Projects, materials (versioned), scenarios and file import/export."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status

from apb.core.errors import ValidationError
from apb_server.deps import AppState, projects, state
from apb_server.schemas import MaterialIn, ProjectIn, ScenarioIn
from apb_server.services.project_service import ProjectService, material_row_dict, project_dict, scenario_dict

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("")
def list_projects(svc: ProjectService = Depends(projects)) -> list[dict[str, Any]]:
    return [project_dict(p, svc.s) for p in svc.list()]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectIn, svc: ProjectService = Depends(projects)) -> dict[str, Any]:
    return project_dict(svc.create(body.name, body.description, body.settings), svc.s)


@router.post("/import", status_code=status.HTTP_201_CREATED)
async def import_project(request: Request, svc: ProjectService = Depends(projects),
                         st: AppState = Depends(state)) -> dict[str, Any]:
    raw = await request.body()
    if len(raw) > st.settings.max_upload_mb * 1024 * 1024:
        raise ValidationError("project file too large", code="IMPORT.TOO_LARGE")
    return project_dict(svc.import_project(json.loads(raw)), svc.s)


@router.get("/{pid}")
def get_project(pid: str, svc: ProjectService = Depends(projects)) -> dict[str, Any]:
    return project_dict(svc.get(pid), svc.s)


@router.put("/{pid}")
def update_project(pid: str, body: ProjectIn, svc: ProjectService = Depends(projects)) -> dict[str, Any]:
    return project_dict(svc.update(pid, body.name, body.description, body.settings), svc.s)


@router.delete("/{pid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(pid: str, svc: ProjectService = Depends(projects)) -> Response:
    svc.delete(pid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{pid}/export")
def export_project(pid: str, svc: ProjectService = Depends(projects)) -> dict[str, Any]:
    return svc.export(pid)


@router.post("/{pid}/load-samples")
def load_samples(pid: str, svc: ProjectService = Depends(projects)) -> dict[str, int]:
    return svc.load_samples(pid)


# ---------------------------------------------------------------------------- materials
@router.get("/{pid}/materials")
def list_materials(pid: str, full: bool = False, svc: ProjectService = Depends(projects)) -> list[dict[str, Any]]:
    return [material_row_dict(m, full) for m in svc.materials(pid)]


@router.post("/{pid}/materials", status_code=status.HTTP_201_CREATED)
def create_material(pid: str, body: MaterialIn, svc: ProjectService = Depends(projects)) -> dict[str, Any]:
    row, _ = svc.upsert_material(pid, body.model_dump(), "created", must_exist=False)
    return material_row_dict(row)


@router.post("/{pid}/materials/import")
async def import_materials(pid: str, file: UploadFile = File(...), svc: ProjectService = Depends(projects),
                           st: AppState = Depends(state)) -> dict[str, Any]:
    content = await file.read(int(st.settings.max_upload_mb * 1024 * 1024) + 1)
    if len(content) > st.settings.max_upload_mb * 1024 * 1024:
        raise ValidationError("file too large", code="IMPORT.TOO_LARGE")
    return svc.import_file(pid, file.filename or "upload", content)


@router.get("/{pid}/materials/{key}")
def get_material(pid: str, key: str, svc: ProjectService = Depends(projects)) -> dict[str, Any]:
    return material_row_dict(svc.material(pid, key))


@router.put("/{pid}/materials/{key}")
def update_material(pid: str, key: str, body: MaterialIn, note: str = "",
                    svc: ProjectService = Depends(projects)) -> dict[str, Any]:
    if body.id != key:
        raise ValidationError("material id in the body must match the URL", code="MATERIAL.ID_MISMATCH")
    row, _ = svc.upsert_material(pid, body.model_dump(), note or "updated", must_exist=True)
    return material_row_dict(row)


@router.delete("/{pid}/materials/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_material(pid: str, key: str, svc: ProjectService = Depends(projects)) -> Response:
    svc.delete_material(pid, key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{pid}/materials/{key}/versions")
def material_versions(pid: str, key: str, svc: ProjectService = Depends(projects)) -> list[dict[str, Any]]:
    return [{"version": v.version, "note": v.note, "actor": v.actor, "created_at": v.created_at.isoformat(),
             "data": v.data} for v in svc.versions(pid, key)]


# ---------------------------------------------------------------------------- scenarios
@router.get("/{pid}/scenarios")
def list_scenarios(pid: str, svc: ProjectService = Depends(projects)) -> list[dict[str, Any]]:
    return [scenario_dict(s) for s in svc.scenarios(pid)]


@router.post("/{pid}/scenarios", status_code=status.HTTP_201_CREATED)
def create_scenario(pid: str, body: ScenarioIn, svc: ProjectService = Depends(projects)) -> dict[str, Any]:
    return scenario_dict(svc.save_scenario(pid, body.name, body.kind, body.input))


@router.put("/{pid}/scenarios/{sid}")
def update_scenario(pid: str, sid: str, body: ScenarioIn, svc: ProjectService = Depends(projects)) -> dict[str, Any]:
    return scenario_dict(svc.save_scenario(pid, body.name, body.kind, body.input, sid))


@router.delete("/{pid}/scenarios/{sid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_scenario(pid: str, sid: str, svc: ProjectService = Depends(projects)) -> Response:
    svc.delete_scenario(pid, sid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
