"""Material catalog: search, browse, create/edit custom materials, compounds, estimates, import/export."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status

from apb.catalog import compounds as compound_db
from apb.core.errors import ValidationError
from apb_server.deps import AppState, catalog, projects, state
from apb_server.routers.calc import Materials
from apb_server.schemas import (
    CatalogMaterialIn,
    CompletenessIn,
    CompoundAddIn,
    DuplicateIn,
    EstimateIn,
    PreflightIn,
    PseudoIn,
)
from apb_server.services.catalog_service import CatalogService
from apb_server.services.project_service import ProjectService

router = APIRouter(prefix="/catalog", tags=["catalog"])


def _doc(body: CatalogMaterialIn) -> tuple[dict[str, Any], bool]:
    d = body.model_dump()
    compute = bool(d.pop("compute_from_composition", True))
    return d, compute


async def _read_upload(file: UploadFile, st: AppState) -> bytes:
    content = await file.read(int(st.settings.max_upload_mb * 1024 * 1024) + 1)
    if len(content) > st.settings.max_upload_mb * 1024 * 1024:
        raise ValidationError("file too large", code="IMPORT.TOO_LARGE")
    return content


@router.get("/materials")
def search(q: str | None = Query(None, max_length=200),
           category: list[str] | None = Query(None), phase: list[str] | None = Query(None),
           product_type: list[str] | None = Query(None), family: list[str] | None = Query(None),
           origin: list[str] | None = Query(None), section: str | None = Query(None, max_length=64),
           tag: str | None = Query(None, max_length=64), has_property: str | None = Query(None, max_length=128),
           prop: str | None = Query(None, max_length=128), prop_min: float | None = None,
           prop_max: float | None = None, prop_unit: str | None = Query(None, max_length=64),
           ready: bool | None = None, template: bool | None = None, sort: str = Query("relevance", max_length=32),
           limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
           cat: CatalogService = Depends(catalog)) -> dict[str, Any]:
    """Search the catalog. ``q`` matches name, synonyms, CAS, formula, tags, product type and sections;
    list filters accept repeated parameters; ``prop``/``prop_min``/``prop_max``/``prop_unit`` filter by a
    property value range (converted to canonical units). The response includes facet counts."""
    return cat.search(q=q, category=category, phase=phase, product_type=product_type, family=family, origin=origin,
                      section=section, tag=tag, has_property=has_property, prop=prop, prop_min=prop_min,
                      prop_max=prop_max, prop_unit=prop_unit, ready=ready, template=template, sort=sort,
                      limit=limit, offset=offset)


@router.post("/materials", status_code=status.HTTP_201_CREATED)
def create(body: CatalogMaterialIn, cat: CatalogService = Depends(catalog)) -> dict[str, Any]:
    """Create a custom material, compound, mixture or stream. Unknown properties may be left out; a
    composition (other catalog entries) is resolved into properties when ``compute_from_composition``."""
    doc, compute = _doc(body)
    row = cat.create(doc, origin="user", compute=compute)
    return cat.detail(row.id)


@router.get("/materials/{entry_id}")
def get(entry_id: str, cat: CatalogService = Depends(catalog)) -> dict[str, Any]:
    return cat.detail(entry_id)


@router.put("/materials/{entry_id}")
def update(entry_id: str, body: CatalogMaterialIn, cat: CatalogService = Depends(catalog)) -> dict[str, Any]:
    doc, compute = _doc(body)
    cat.update(entry_id, doc, compute=compute)
    return cat.detail(entry_id)


@router.delete("/materials/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(entry_id: str, cat: CatalogService = Depends(catalog)) -> Response:
    cat.delete(entry_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/materials/{entry_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate(entry_id: str, body: DuplicateIn | None = None, cat: CatalogService = Depends(catalog)
              ) -> dict[str, Any]:
    body = body or DuplicateIn.model_validate({})
    row = cat.duplicate(entry_id, body.id, body.name)
    return cat.detail(row.id)


@router.post("/materials/{entry_id}/estimate")
def estimate(entry_id: str, body: EstimateIn | None = None, cat: CatalogService = Depends(catalog)
             ) -> dict[str, Any]:
    """Estimate missing properties by correlation (preview, or ``apply`` to a writable entry). Estimates never
    replace existing values and are labelled correlated/estimated with their method and uncertainty."""
    body = body or EstimateIn.model_validate({})
    return cat.estimate(entry_id, apply=body.apply, targets=body.targets)


@router.post("/materials/{entry_id}/compute")
def compute(entry_id: str, cat: CatalogService = Depends(catalog)) -> dict[str, Any]:
    """Recalculate a mixture's properties from its composition."""
    return cat.compute(entry_id)


@router.get("/materials/{entry_id}/completeness")
def entry_completeness(entry_id: str, cat: CatalogService = Depends(catalog)) -> dict[str, Any]:
    return cat.detail(entry_id)["completeness_report"]


@router.post("/completeness")
def completeness(body: CompletenessIn, cat: CatalogService = Depends(catalog)) -> dict[str, Any]:
    """Completeness of a material document that is not (yet) stored - e.g. while editing a custom material."""
    doc = body.material.model_dump()
    doc.pop("compute_from_composition", None)
    return cat.completeness_for(doc, body.product_type)


@router.post("/preflight")
def preflight(body: PreflightIn, cat: CatalogService = Depends(catalog), svc: ProjectService = Depends(projects)
              ) -> dict[str, Any]:
    """Check a prospective blend: component completeness, amount basis (blocking errors) and per-property
    coverage. ``requires_acknowledgement`` means the blend can run but the user should confirm the warnings."""
    res = Materials(svc, cat, body.project_id)
    comps = []
    for c in body.components:
        if c.recipe is not None:
            raise ValidationError("preflight checks materials only; check nested blends separately",
                                  code="PREFLIGHT.NESTED")
        doc = res.doc(c.material_id, c.catalog_id, c.material)
        comps.append({"material": doc, "amount": c.amount, "unit": c.unit, "catalog_id": c.catalog_id})
    return cat.preflight(comps, properties=body.properties, normalize=body.normalize)


@router.post("/import")
async def import_file(file: UploadFile = File(...), cat: CatalogService = Depends(catalog),
                      st: AppState = Depends(state)) -> dict[str, Any]:
    """Import materials from CSV/XLSX (long or wide layout, see docs) or JSON (material, list or catalog pack).
    Units and composition bases are validated; quality, confidence, uncertainty and source columns are kept."""
    content = await _read_upload(file, st)
    return cat.import_file(file.filename or "upload", content)


@router.get("/export")
def export(format: str = Query("json", pattern="^(json|csv|xlsx)$"), ids: str | None = Query(None, max_length=20000),
           cat: CatalogService = Depends(catalog)) -> Response:
    sel = [i.strip() for i in ids.split(",") if i.strip()] if ids else None
    body, media, ext = cat.export(sel, format)
    return Response(body, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="apb-catalog.{ext}"'})


@router.get("/compounds/search")
def compound_search(q: str = Query(min_length=2, max_length=128), limit: int = Query(25, ge=1, le=100)
                    ) -> list[dict[str, Any]]:
    """Search the pure-compound database (chemicals/thermo, ~70 000 compounds) by name, synonym, CAS or formula."""
    return [h.to_dict() for h in compound_db.search(q, limit)]


@router.post("/compounds", status_code=status.HTTP_201_CREATED)
def compound_add(body: CompoundAddIn, cat: CatalogService = Depends(catalog)) -> dict[str, Any]:
    """Add a pure compound to the catalog with properties from the compound database (source-labelled)."""
    row = cat.add_compound(body.identifier, liquefied=body.liquefied, entry_id=body.id, name=body.name)
    return cat.detail(row.id)


@router.post("/pseudo-components")
def pseudo(body: PseudoIn, cat: CatalogService = Depends(catalog), svc: ProjectService = Depends(projects)
           ) -> dict[str, Any]:
    """Pseudo-components (boiling-range lumps) from a material's assay/distillation curve."""
    doc = Materials(svc, cat, body.project_id).doc(body.material_id, body.catalog_id, body.material)
    return cat.pseudo(doc, n=body.n, cut_points_c=body.cut_points_c, save=body.save, prefix=body.prefix)


@router.get("/taxonomy")
def taxonomy(cat: CatalogService = Depends(catalog)) -> dict[str, Any]:
    """Categories, phases, product types, refinery sections, chemical families, completeness profiles, estimators."""
    return cat.taxonomy()


@router.get("/packs")
def packs(cat: CatalogService = Depends(catalog)) -> dict[str, Any]:
    """Loaded data packs and plugins (with any load issues) and entry counts by origin."""
    return cat.packs()
