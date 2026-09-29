"""Global material catalog: persistence, search, editing, import/export, compounds, estimates, pseudo-components.

Read-only entries (origins ``builtin``, ``sample``, ``plugin``) are synchronised from the engine's catalog
at start-up and replaced when their content changes; they cannot be edited or deleted - "duplicate" makes an
editable copy. Every other origin (``user``, ``import``, ``compound_db``, ``assay``) is owned by the database.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import re
from typing import Any

from sqlalchemy import and_, case, delete, exists, func, select
from sqlalchemy.orm import Session

from apb import ENGINE_VERSION
from apb.blending.basis import augment, compute_fractions
from apb.blending.engine import _phase_scope_problem
from apb.catalog import compounds as compound_db
from apb.catalog.completeness import completeness, summary
from apb.catalog.entry import ORIGINS, CatalogEntry
from apb.catalog.pseudo import pseudo_components
from apb.catalog.registry import Catalog
from apb.core.errors import NotFoundError, ValidationError
from apb.correlations.registry import apply_estimates, estimate_missing
from apb.io.serialization import material_from_dict, material_to_dict
from apb.io.tables import _safe_cell, materials_from_rows, read_csv_rows, read_xlsx_sheets
from apb.models.material import MaterialCategory, Phase
from apb.plugins import Environment
from apb_server.db import CatalogMaterialRow, CatalogPropertyIndex
from apb_server.jsonutil import jsonable
from apb_server.services.calc_service import audit

READ_ONLY_ORIGINS = {"builtin", "sample", "plugin"}
HEADLINE = ("density", "sulfur", "molecular_weight", "hhv", "kinematic_viscosity", "normal_boiling_point",
            "flash_point", "ron", "cetane_number")
CATALOG_COLUMNS = {"product_type", "cas", "formula", "family", "synonyms", "refinery_sections", "notes",
                   "references", "description", "tags"}
FACETS = ("category", "phase", "product_type", "family", "origin")
SORTS = {"name": CatalogMaterialRow.name, "category": CatalogMaterialRow.category,
         "origin": CatalogMaterialRow.origin, "updated": CatalogMaterialRow.updated_at,
         "completeness": CatalogMaterialRow.completeness_score}
_ID_SAFE = re.compile(r"[^A-Za-z0-9_.:\-]+")


def _hash(doc: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(jsonable(doc), sort_keys=True, default=str).encode()).hexdigest()


def _search_text(entry: CatalogEntry) -> str:
    extra = [f"section:{s}" for s in entry.refinery_sections] + [f"tag:{t.lower()}" for t in entry.material.tags]
    return (entry.search_text() + " " + " ".join(extra)).lower()


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class CatalogService:
    def __init__(self, session: Session, env: Environment, actor: str) -> None:
        self.s, self.env, self.actor = session, env, actor

    # ------------------------------------------------------------------ rows <-> entries
    def _entry(self, row: CatalogMaterialRow) -> CatalogEntry:
        return CatalogEntry.from_dict(row.data, self.env.properties, origin=row.origin, pack=row.pack)

    def _report(self, entry: CatalogEntry) -> dict[str, Any]:
        return completeness(entry.material, self.env.profiles, product_type=entry.product_type)

    def _fill_row(self, row: CatalogMaterialRow, entry: CatalogEntry, *, read_only: bool) -> None:
        doc = entry.to_dict()
        doc.pop("issues", None)
        m = entry.material
        rep = self._report(entry)
        head = {}
        for pid in HEADLINE:
            pv = m.properties.best(pid, 288.15) if pid == "density" else m.properties.best(pid)
            if pv is not None:
                head[pid] = {"value": pv.value, "unit": pv.unit, "temperature": pv.conditions.temperature,
                             "quality": pv.quality.value, "entered_value": pv.entered_value,
                             "entered_unit": pv.entered_unit}
        row.name, row.category, row.phase = m.name, m.category.value, m.phase.value
        row.product_type, row.family, row.origin, row.pack = entry.product_type, entry.family, entry.origin, entry.pack
        row.cas, row.formula, row.template, row.read_only = entry.cas, entry.formula, entry.template, read_only
        row.tags, row.sections = list(m.tags), list(entry.refinery_sections)
        row.search_text = _search_text(entry)
        row.data = jsonable(doc)
        row.completeness = {**summary(rep), "headline": head}
        row.completeness_score, row.ready = rep["score"], rep["ready"]
        row.property_count = len(m.properties.ids())
        row.content_hash = _hash(doc)
        row.values = [CatalogPropertyIndex(property_id=pv.property_id, value=pv.value,
                                           temperature=pv.conditions.temperature, quality=pv.quality.value,
                                           confidence=pv.confidence.label) for pv in m.properties]

    def row(self, entry_id: str) -> CatalogMaterialRow:
        r = self.s.get(CatalogMaterialRow, entry_id)
        if r is None:
            raise NotFoundError(f"catalog entry '{entry_id}' not found", code="CATALOG.UNKNOWN", entry=entry_id)
        return r

    # ------------------------------------------------------------------ sync (start-up)
    def sync(self) -> dict[str, int]:
        """Mirror read-only catalog entries from the engine environment into the database."""
        stats = {"inserted": 0, "updated": 0, "unchanged": 0, "removed": 0}
        live: set[str] = set()
        existing = {r.id: r for r in self.s.scalars(select(CatalogMaterialRow))}
        for entry in self.env.catalog:
            if entry.origin not in READ_ONLY_ORIGINS:
                continue
            live.add(entry.id)
            row = existing.get(entry.id)
            if row is not None and not row.read_only:
                continue  # never overwrite a user-owned entry that happens to share an id
            doc = entry.to_dict()
            doc.pop("issues", None)
            if row is not None and row.content_hash == _hash(doc):
                stats["unchanged"] += 1
                continue
            if row is None:
                row = CatalogMaterialRow(id=entry.id, created_by="system", version=1)
                self.s.add(row)
                stats["inserted"] += 1
            else:
                row.version += 1
                stats["updated"] += 1
            self._fill_row(row, entry, read_only=True)
        for rid, row in existing.items():
            if row.read_only and rid not in live:
                self.s.delete(row)
                stats["removed"] += 1
        self.s.commit()
        return stats

    # ------------------------------------------------------------------ search
    def search(self, *, q: str | None = None, category: list[str] | None = None, phase: list[str] | None = None,
               product_type: list[str] | None = None, family: list[str] | None = None,
               origin: list[str] | None = None, section: str | None = None, tag: str | None = None,
               has_property: str | None = None, prop: str | None = None, prop_min: float | None = None,
               prop_max: float | None = None, prop_unit: str | None = None, ready: bool | None = None,
               template: bool | None = None, sort: str = "relevance", limit: int = 50, offset: int = 0
               ) -> dict[str, Any]:
        conds: dict[str, list[Any]] = {k: [] for k in ("text", *FACETS, "other")}
        for term in (q or "").lower().split()[:10]:
            conds["text"].append(CatalogMaterialRow.search_text.like(_like(term), escape="\\"))
        for facet, values in (("category", category), ("phase", phase), ("product_type", product_type),
                              ("family", family), ("origin", origin)):
            if values:
                conds[facet].append(getattr(CatalogMaterialRow, facet).in_(values))
        if section:
            conds["other"].append(CatalogMaterialRow.search_text.like(_like(f"section:{section}"), escape="\\"))
        if tag:
            conds["other"].append(CatalogMaterialRow.search_text.like(_like(f"tag:{tag.lower()}"), escape="\\"))
        if has_property:
            pid = self.env.properties.resolve(has_property).id
            conds["other"].append(exists().where(CatalogPropertyIndex.material_id == CatalogMaterialRow.id,
                                                 CatalogPropertyIndex.property_id == pid))
        if prop and (prop_min is not None or prop_max is not None):
            d = self.env.properties.resolve(prop)
            unit = prop_unit or d.canonical_unit
            lo = None if prop_min is None else d.to_canonical(prop_min, unit)[0]
            hi = None if prop_max is None else d.to_canonical(prop_max, unit)[0]
            c = [CatalogPropertyIndex.material_id == CatalogMaterialRow.id, CatalogPropertyIndex.property_id == d.id]
            if lo is not None:
                c.append(CatalogPropertyIndex.value >= lo)
            if hi is not None:
                c.append(CatalogPropertyIndex.value <= hi)
            conds["other"].append(exists().where(and_(*c)))
        if ready is not None:
            conds["other"].append(CatalogMaterialRow.ready == ready)
        if template is not None:
            conds["other"].append(CatalogMaterialRow.template == template)

        def where(skip: str | None = None) -> list[Any]:
            return [c for k, cs in conds.items() if k != skip for c in cs]

        base = select(CatalogMaterialRow).where(*where())
        total = self.s.scalar(select(func.count()).select_from(base.subquery())) or 0
        phrase = " ".join((q or "").lower().split())
        if sort == "relevance" and phrase:
            name = func.lower(CatalogMaterialRow.name)
            # exact id/name, then name prefix, then any word of the name, then everything else (e.g. synonyms)
            order = case((func.lower(CatalogMaterialRow.id) == phrase, 0), (name == phrase, 0),
                         (name.like(_like(phrase)[1:], escape="\\"), 1),
                         (name.like(_like(" " + phrase), escape="\\"), 2), else_=3).asc()
        else:
            col = SORTS.get(sort.lstrip("-"), CatalogMaterialRow.name)
            order = col.desc() if sort.startswith("-") else col.asc()
        rows = self.s.scalars(base.order_by(order, CatalogMaterialRow.name).limit(max(1, min(limit, 500)))
                              .offset(max(0, offset)))
        facets: dict[str, list[dict[str, Any]]] = {}
        for facet in FACETS:
            fcol = getattr(CatalogMaterialRow, facet)
            res = self.s.execute(select(fcol, func.count()).where(*where(facet)).group_by(fcol)
                                 .order_by(func.count().desc()))
            facets[facet] = [{"value": v, "count": n} for v, n in res if v is not None]
        return {"total": total, "offset": offset, "limit": limit, "items": [self.summary(r) for r in rows],
                "facets": facets}

    def summary(self, r: CatalogMaterialRow) -> dict[str, Any]:
        return {"id": r.id, "name": r.name, "category": r.category, "phase": r.phase, "product_type": r.product_type,
                "family": r.family, "origin": r.origin, "pack": r.pack, "cas": r.cas, "formula": r.formula,
                "template": r.template, "read_only": r.read_only, "tags": r.tags, "sections": r.sections,
                "completeness": r.completeness, "property_count": r.property_count, "version": r.version,
                "synonyms": (r.data.get("synonyms") or [])[:5], "has_composition": bool(r.data.get("composition")),
                "has_distillation": bool(r.data.get("distillation")), "updated_at": r.updated_at.isoformat()}

    def detail(self, entry_id: str) -> dict[str, Any]:
        r = self.row(entry_id)
        entry = self._entry(r)
        return {**self.summary(r), "data": r.data, "completeness_report": self._report(entry),
                "issues": [i.to_dict() for i in entry.issues]}

    def material_doc(self, entry_id: str) -> dict[str, Any]:
        """The entry as a plain material document (for blends and project copies)."""
        data = copy.deepcopy(self.row(entry_id).data)
        data["tags"] = list(dict.fromkeys([*data.get("tags", []), f"catalog:{entry_id}"]))
        return data

    # ------------------------------------------------------------------ create / edit
    def _new_entry(self, doc: dict[str, Any], origin: str) -> CatalogEntry:
        if origin not in ORIGINS or origin in READ_ONLY_ORIGINS:
            raise ValidationError(f"origin '{origin}' cannot be written by users")
        d = copy.deepcopy(doc)
        for k in ("origin", "pack", "version", "issues", "read_only"):
            d.pop(k, None)
        return CatalogEntry.from_dict(d, self.env.properties, origin=origin, pack=d.get("pack") or origin)

    def create(self, doc: dict[str, Any], *, origin: str = "user", compute: bool = True,
               note: str = "created") -> CatalogMaterialRow:
        entry = self._new_entry(doc, origin)
        if self.s.get(CatalogMaterialRow, entry.id) is not None:
            raise ValidationError(f"catalog entry '{entry.id}' already exists", code="CATALOG.EXISTS", entry=entry.id)
        if compute and entry.material.composition:
            self._compute(entry)
        row = CatalogMaterialRow(id=entry.id, created_by=self.actor, version=1)
        self.s.add(row)
        self._fill_row(row, entry, read_only=False)
        audit(self.s, self.actor, f"catalog.{note}", "catalog_material", entry.id, None, origin=origin)
        self.s.commit()
        return row

    def update(self, entry_id: str, doc: dict[str, Any], *, compute: bool = True) -> CatalogMaterialRow:
        row = self.row(entry_id)
        self._writable(row)
        if doc.get("id", entry_id) != entry_id:
            raise ValidationError("the entry id in the body must match the URL", code="CATALOG.ID_MISMATCH")
        entry = self._new_entry({**doc, "id": entry_id}, row.origin)
        if compute and entry.material.composition:
            self._compute(entry)
        row.version += 1
        self._fill_row(row, entry, read_only=False)
        audit(self.s, self.actor, "catalog.update", "catalog_material", entry_id, None, version=row.version)
        self.s.commit()
        return row

    def delete(self, entry_id: str) -> None:
        row = self.row(entry_id)
        self._writable(row)
        self.s.delete(row)
        audit(self.s, self.actor, "catalog.delete", "catalog_material", entry_id, None)
        self.s.commit()

    def duplicate(self, entry_id: str, new_id: str | None = None, name: str | None = None) -> CatalogMaterialRow:
        src = self.row(entry_id)
        doc = copy.deepcopy(src.data)
        base = new_id or f"{entry_id}-copy"
        nid, k = base, 2
        while self.s.get(CatalogMaterialRow, nid) is not None:
            nid, k = f"{base}-{k}", k + 1
        doc.update(id=nid, name=name or f"{src.name} (copy)", template=False,
                   notes=(doc.get("notes") or "") + f" Duplicated from catalog entry '{entry_id}' v{src.version}.")
        doc["tags"] = list(dict.fromkeys([t for t in doc.get("tags", []) if t != "template"] + [f"from:{entry_id}"]))
        return self.create(doc, origin="user", compute=False, note="duplicate")

    @staticmethod
    def _writable(row: CatalogMaterialRow) -> None:
        if row.read_only:
            raise ValidationError(f"catalog entry '{row.id}' is {row.origin} data and read-only: duplicate it to "
                                  "make an editable copy", code="CATALOG.READ_ONLY", entry=row.id)

    # ------------------------------------------------------------------ composition, estimates, completeness
    def _compute(self, entry: CatalogEntry) -> list[Any]:
        cat = Catalog(self.env.properties, self.env.engine, vocabularies=self.env.catalog.vocabularies)
        for cid in entry.material.composition:
            r = self.s.get(CatalogMaterialRow, cid)
            if r is not None:
                cat.add(self._entry(r))
        cat.add(entry)
        return cat.compute_from_composition(entry)

    def compute(self, entry_id: str) -> dict[str, Any]:
        row = self.row(entry_id)
        self._writable(row)
        entry = self._entry(row)
        if not entry.material.composition:
            raise ValidationError(f"catalog entry '{entry_id}' has no composition", code="CATALOG.NO_COMPOSITION")
        issues = self._compute(entry)
        row.version += 1
        self._fill_row(row, entry, read_only=False)
        audit(self.s, self.actor, "catalog.compute", "catalog_material", entry_id, None)
        self.s.commit()
        return {"entry": self.detail(entry_id), "issues": [i.to_dict() for i in issues]}

    def estimate(self, entry_id: str, *, apply: bool = False, targets: list[str] | None = None) -> dict[str, Any]:
        row = self.row(entry_id)
        entry = self._entry(row)
        ests = estimate_missing(entry.material, self.env.correlations, targets=set(targets) if targets else None)
        applied = 0
        if apply and ests:
            self._writable(row)
            applied = apply_estimates(entry.material, ests)
            row.version += 1
            self._fill_row(row, entry, read_only=False)
            audit(self.s, self.actor, "catalog.estimate", "catalog_material", entry_id, None, applied=applied)
            self.s.commit()
        return {"estimates": [e.to_dict() for e in ests], "applied": applied,
                "completeness": self._report(entry) if applied else None}

    def completeness_for(self, doc: dict[str, Any], product_type: str | None = None) -> dict[str, Any]:
        m, issues = material_from_dict(doc, self.env.properties)
        rep = completeness(m, self.env.profiles, product_type=product_type or doc.get("product_type"))
        rep["issues"] = [i.to_dict() for i in issues]
        return rep

    def preflight(self, components: list[dict[str, Any]], *, properties: list[str] | None = None,
                  normalize: bool = False) -> dict[str, Any]:
        """Check a prospective blend before it is run.

        ``components``: ``[{"material": doc, "amount": x, "unit": u, "product_type": ...}]``. Returns each
        component's completeness, whether the amounts are on a usable basis (blocking errors, e.g. vol% of a
        gas with a liquid), and per-property coverage: which components lack a value (the blend reports such
        properties as a range or not at all) and where the property does not apply to the phases present.
        """
        mats, props, amounts, units, comps = [], [], [], [], []
        errors: list[dict[str, Any]] = []
        for c in components:
            m, iss = material_from_dict(c["material"], self.env.properties)
            ps, _ = augment(m)
            rep = completeness(m, self.env.profiles, product_type=c.get("product_type")
                               or c["material"].get("product_type"))
            mats.append(m)
            props.append(ps)
            amounts.append(float(c["amount"]))
            units.append(str(c["unit"]))
            comps.append({"material_id": m.id, "name": m.name, "phase": m.phase.value, "amount": c["amount"],
                          "unit": c["unit"], "catalog_id": c.get("catalog_id"), **summary(rep),
                          "issues": [i.to_dict() for i in iss]})
        fractions = None
        try:
            fs = compute_fractions(mats, props, amounts, units, normalize=normalize)
            fractions = fs.to_dict()
        except ValidationError as exc:
            errors.append({"code": exc.code, "message": str(exc)})
        wanted = properties or sorted({pid for ps in props for pid in ps.ids()})
        coverage = []
        for pid in wanted:
            try:
                d = self.env.properties.resolve(pid)
            except NotFoundError:
                continue
            have = [m.name for m, ps in zip(mats, props, strict=True) if ps.has(d.id)]
            lacking = [m.name for m, ps in zip(mats, props, strict=True) if not ps.has(d.id)]
            problem = _phase_scope_problem(d.phase_scope, mats)
            status = ("not_applicable" if problem else "complete" if not lacking
                      else "missing" if not have else "partial")
            coverage.append({"property_id": d.id, "name": d.name, "status": status, "have": have,
                             "missing": lacking, "phase_scope": d.phase_scope, "reason": problem})
        warnings = []
        for c in comps:
            if not c["ready"]:
                warnings.append({"code": "PREFLIGHT.INCOMPLETE", "material_id": c["material_id"],
                                 "message": f"{c['name']}: required properties missing or unreliable - "
                                            f"{', '.join(c['missing_required'])}"})
            if c["estimated_required"]:
                warnings.append({"code": "PREFLIGHT.ESTIMATED", "material_id": c["material_id"],
                                 "message": f"{c['name']}: required properties are estimates only - "
                                            f"{', '.join(c['estimated_required'])}"})
        partial = [c["property_id"] for c in coverage if c["status"] == "partial"]
        if partial:
            warnings.append({"code": "PREFLIGHT.PARTIAL", "message": f"{len(partial)} properties are missing for "
                                                                     "some components and will be reported as a "
                                                                     "range or omitted", "properties": partial})
        if fractions:
            warnings.extend({"code": i["code"], "message": i["message"]} for i in fractions["issues"])
        return {"ok": not errors, "requires_acknowledgement": bool(warnings), "errors": errors,
                "warnings": warnings, "components": comps, "fractions": fractions, "coverage": coverage}

    # ------------------------------------------------------------------ compounds and pseudo-components
    def add_compound(self, identifier: str, *, liquefied: bool = False, entry_id: str | None = None,
                     name: str | None = None) -> CatalogMaterialRow:
        entry = compound_db.build_entry(identifier, self.env.properties, entry_id=entry_id, name=name,
                                        liquefied=liquefied, origin="compound_db")
        existing = self.s.get(CatalogMaterialRow, entry.id)
        if existing is not None:
            return existing
        dup = self.s.scalar(select(CatalogMaterialRow).where(CatalogMaterialRow.cas == entry.cas,
                                                             CatalogMaterialRow.origin.in_(["builtin", "compound_db"])))
        if dup is not None and not liquefied and "liquefied" not in (dup.tags or []):
            return dup  # already in the catalog (e.g. built-in toluene)
        doc = entry.to_dict()
        doc.pop("issues", None)
        row = CatalogMaterialRow(id=entry.id, created_by=self.actor, version=1)
        self.s.add(row)
        self._fill_row(row, CatalogEntry.from_dict(doc, self.env.properties, origin="compound_db",
                                                   pack="compound_db"), read_only=False)
        audit(self.s, self.actor, "catalog.compound_add", "catalog_material", entry.id, None, cas=entry.cas)
        self.s.commit()
        return row

    def pseudo(self, doc: dict[str, Any], *, n: int = 8, cut_points_c: list[float] | None = None,
               save: bool = False, prefix: str | None = None) -> dict[str, Any]:
        m, _ = material_from_dict(doc, self.env.properties)
        entries = pseudo_components(m, self.env.properties, self.env.engine, n=n, cut_points_c=cut_points_c,
                                    prefix=prefix)
        saved = []
        if save:
            for e in entries:
                d = e.to_dict()
                d.pop("issues", None)
                if self.s.get(CatalogMaterialRow, e.id) is not None:
                    raise ValidationError(f"catalog entry '{e.id}' already exists: choose another prefix",
                                          code="CATALOG.EXISTS")
                row = CatalogMaterialRow(id=e.id, created_by=self.actor, version=1)
                self.s.add(row)
                self._fill_row(row, CatalogEntry.from_dict(d, self.env.properties, origin="assay", pack="assay"),
                               read_only=False)
                saved.append(e.id)
            audit(self.s, self.actor, "catalog.pseudo_components", "catalog_material", m.id, None, created=saved)
            self.s.commit()
        return {"pseudo_components": [{"id": e.id, "name": e.name, "data": jsonable(material_to_dict(e.material)),
                                       "issues": [i.to_dict() for i in e.issues]} for e in entries], "saved": saved}

    # ------------------------------------------------------------------ import / export
    def import_file(self, filename: str, content: bytes) -> dict[str, Any]:
        name = filename.lower()
        issues: list[Any] = []
        docs: list[dict[str, Any]] = []
        if name.endswith(".json"):
            doc = json.loads(content.decode("utf-8"))
            if isinstance(doc, list):
                docs = [d for d in doc if isinstance(d, dict)]
            elif isinstance(doc, dict):
                docs = list(doc.get("materials") or []) if "materials" in doc else [doc]
            else:
                raise ValidationError("JSON import must be a material, a list of materials or a catalog pack",
                                      code="IMPORT.JSON_SHAPE")
        elif name.endswith((".csv", ".xlsx")):
            if name.endswith(".csv"):
                rows, dist = read_csv_rows(content), None
            else:
                sheets = read_xlsx_sheets(content)
                rows, dist = sheets.get("materials") or next(iter(sheets.values()), []), sheets.get("distillation")
            extra: dict[str, dict[str, Any]] = {}
            clean_rows = []
            for r in rows:
                mid = str(r.get("material_id") or "").strip()
                for k in CATALOG_COLUMNS:
                    if r.get(k) not in (None, ""):
                        extra.setdefault(mid, {})[k] = r[k]
                clean_rows.append({k: v for k, v in r.items() if k not in CATALOG_COLUMNS})
            mats, issues = materials_from_rows(clean_rows, self.env.properties, dist)
            for m in mats:
                d = material_to_dict(m)
                for k, v in extra.get(m.id, {}).items():
                    if k in ("synonyms", "refinery_sections", "references", "tags"):
                        d[k] = [s.strip() for s in str(v).replace(",", ";").split(";") if s.strip()]
                    else:
                        d[k] = str(v)
                docs.append(d)
        else:
            raise ValidationError("unsupported file type (use .json, .csv or .xlsx)", code="IMPORT.FILE_TYPE")
        created, updated, rejected = [], [], []
        for d in docs:
            d = dict(d)
            d.setdefault("notes", f"Imported from {filename[:100]}")
            eid = str(d.get("id") or "")
            try:
                row = self.s.get(CatalogMaterialRow, eid)
                if row is not None and not row.read_only:
                    self.update(eid, d)
                    updated.append(eid)
                elif row is not None:
                    raise ValidationError(f"'{eid}' is a read-only {row.origin} entry; rename the imported material")
                else:
                    self.create(d, origin="import", note="import")
                    created.append(eid)
            except (ValidationError, NotFoundError) as exc:
                self.s.rollback()
                rejected.append({"id": eid, "error": str(exc)})
        audit(self.s, self.actor, "catalog.import", "catalog", filename[:128], None, created=len(created),
              updated=len(updated), rejected=len(rejected))
        self.s.commit()
        return {"created": created, "updated": updated, "rejected": rejected,
                "issues": [i.to_dict() for i in issues]}

    def export(self, ids: list[str] | None, fmt: str) -> tuple[bytes, str, str]:
        stmt = select(CatalogMaterialRow).order_by(CatalogMaterialRow.name)
        if ids:
            stmt = stmt.where(CatalogMaterialRow.id.in_(ids))
        rows = list(self.s.scalars(stmt))
        if fmt == "json":
            pack = {"pack": {"id": "apb_export", "name": "APB catalog export", "engine_version": ENGINE_VERSION},
                    "materials": [r.data for r in rows]}
            return json.dumps(pack, indent=1, ensure_ascii=False).encode(), "application/json", "json"
        import pandas as pd
        records = []
        for r in rows:
            for p in r.data.get("properties", []):
                src = p.get("source") or {}
                records.append({
                    "material_id": r.id, "material_name": r.name, "category": r.category, "phase": r.phase,
                    "product_type": r.product_type, "cas": r.cas, "formula": r.formula, "origin": r.origin,
                    "property": p.get("property"), "value": p.get("value"), "unit": p.get("unit"),
                    "canonical_value": p.get("canonical_value"), "canonical_unit": p.get("canonical_unit"),
                    "temperature": p.get("temperature"), "temperature_unit": p.get("temperature_unit"),
                    "quality": p.get("quality"), "confidence": p.get("confidence"),
                    "uncertainty": p.get("uncertainty"), "uncertainty_unit": p.get("uncertainty_unit"),
                    "source": src.get("reference"), "source_kind": src.get("kind"), "method": p.get("method")})
        df = pd.DataFrame.from_records(records).map(_safe_cell) if records else pd.DataFrame(
            columns=["material_id", "property", "value", "unit"])
        if fmt == "csv":
            return df.to_csv(index=False).encode("utf-8"), "text/csv; charset=utf-8", "csv"
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
            df.to_excel(xw, sheet_name="properties", index=False)
            pd.DataFrame.from_records([{k: v for k, v in self.summary(r).items() if not isinstance(v, dict | list)}
                                       for r in rows]).map(_safe_cell).to_excel(xw, sheet_name="materials",
                                                                                index=False)
        return buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"

    # ------------------------------------------------------------------ taxonomy
    def taxonomy(self) -> dict[str, Any]:
        v = self.env.catalog.vocabularies
        return {"categories": [c.value for c in MaterialCategory], "phases": [p.value for p in Phase],
                "origins": list(ORIGINS), "product_types": [t.to_dict() for t in v["product_types"].all()],
                "refinery_sections": [t.to_dict() for t in v["refinery_sections"].all()],
                "families": [t.to_dict() for t in v["families"].all()],
                "profiles": [p.to_dict() for p in self.env.profiles.profiles.values()],
                "estimators": [e.to_dict() for e in self.env.correlations.all()]}

    def packs(self) -> dict[str, Any]:
        counts = dict(self.s.execute(select(CatalogMaterialRow.origin, func.count())
                                     .group_by(CatalogMaterialRow.origin)).all())
        return {"packs": [p.to_dict() for p in self.env.catalog.packs.values()], "plugins": self.env.plugins,
                "issues": [i.to_dict() for i in (*self.env.catalog.issues, *self.env.plugin_issues)],
                "counts_by_origin": counts, "compound_database": compound_db.available()}

    def cleanup_orphans(self) -> int:  # pragma: no cover - maintenance helper
        res = self.s.execute(delete(CatalogPropertyIndex).where(
            ~exists().where(CatalogMaterialRow.id == CatalogPropertyIndex.material_id)))
        self.s.commit()
        return int(getattr(res, "rowcount", 0) or 0)


def safe_id(text: str) -> str:
    return _ID_SAFE.sub("_", text.strip())[:128] or "material"


__all__ = ["CatalogService", "safe_id"]
