"""Projects, versioned materials, scenarios, import/export - with audit trail."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apb import ENGINE_VERSION
from apb.core.errors import NotFoundError, ValidationError
from apb.io.serialization import material_from_dict
from apb.io.tables import materials_from_rows, read_csv_rows, read_xlsx_sheets
from apb.io.serialization import material_to_dict
from apb.properties.registry import PropertyRegistry
from apb.samples import raw_samples
from apb_server.db import MaterialRow, MaterialVersion, Project, ScenarioRow
from apb_server.jsonutil import jsonable
from apb_server.services.calc_service import audit

MAX_MATERIALS_PER_PROJECT = 5000


def project_dict(p: Project, session: Session | None = None) -> dict[str, Any]:
    d = {"id": p.id, "name": p.name, "description": p.description, "settings": p.settings,
         "created_at": p.created_at.isoformat(), "updated_at": p.updated_at.isoformat()}
    if session is not None:
        d["material_count"] = session.scalar(select(func.count()).select_from(MaterialRow)
                                             .where(MaterialRow.project_id == p.id))
        d["scenario_count"] = session.scalar(select(func.count()).select_from(ScenarioRow)
                                             .where(ScenarioRow.project_id == p.id))
    return d


def material_row_dict(m: MaterialRow, full: bool = True) -> dict[str, Any]:
    d = {"key": m.key, "name": m.name, "category": m.category, "version": m.version,
         "updated_at": m.updated_at.isoformat()}
    if full:
        d["data"] = m.data
    else:
        d["property_count"] = len(m.data.get("properties", []))
        d["has_distillation"] = bool(m.data.get("distillation"))
        d["stream_role"] = m.data.get("stream_role")
        d["phase"] = m.data.get("phase")
    return d


def scenario_dict(s: ScenarioRow) -> dict[str, Any]:
    return {"id": s.id, "name": s.name, "kind": s.kind, "input": s.input, "last_calculation_id": s.last_calculation_id,
            "updated_at": s.updated_at.isoformat()}


class ProjectService:
    def __init__(self, session: Session, registry: PropertyRegistry, actor: str) -> None:
        self.s, self.registry, self.actor = session, registry, actor

    # ------------------------------------------------------------------ projects
    def list(self) -> list[Project]:
        return list(self.s.scalars(select(Project).order_by(Project.updated_at.desc())))

    def get(self, pid: str) -> Project:
        p = self.s.get(Project, pid)
        if p is None:
            raise NotFoundError(f"project '{pid}' not found", code="PROJECT.UNKNOWN")
        return p

    def create(self, name: str, description: str = "", settings: dict | None = None) -> Project:
        p = Project(name=name, description=description, settings=settings or {})
        self.s.add(p)
        self.s.flush()
        audit(self.s, self.actor, "project.create", "project", p.id, p.id, name=name)
        self.s.commit()
        return p

    def update(self, pid: str, name: str, description: str, settings: dict) -> Project:
        p = self.get(pid)
        p.name, p.description, p.settings = name, description, settings
        audit(self.s, self.actor, "project.update", "project", p.id, p.id, name=name)
        self.s.commit()
        return p

    def delete(self, pid: str) -> None:
        p = self.get(pid)
        audit(self.s, self.actor, "project.delete", "project", p.id, p.id, name=p.name)
        self.s.delete(p)
        self.s.commit()

    # ------------------------------------------------------------------ materials
    def _validate(self, data: dict[str, Any]) -> dict[str, Any]:
        material_from_dict(data, self.registry)  # raises ValidationError with a precise message
        return jsonable(data)

    def materials(self, pid: str) -> list[MaterialRow]:
        self.get(pid)
        return list(self.s.scalars(select(MaterialRow).where(MaterialRow.project_id == pid).order_by(MaterialRow.key)))

    def material(self, pid: str, key: str) -> MaterialRow:
        m = self.s.scalar(select(MaterialRow).where(MaterialRow.project_id == pid, MaterialRow.key == key))
        if m is None:
            raise NotFoundError(f"material '{key}' not found in project", code="MATERIAL.UNKNOWN", material=key)
        return m

    def upsert_material(self, pid: str, data: dict[str, Any], note: str = "", *, must_exist: bool | None = None,
                        commit: bool = True) -> tuple[MaterialRow, bool]:
        self.get(pid)
        data = self._validate(data)
        key = data["id"]
        existing = self.s.scalar(select(MaterialRow).where(MaterialRow.project_id == pid, MaterialRow.key == key))
        if must_exist is True and existing is None:
            raise NotFoundError(f"material '{key}' not found in project", code="MATERIAL.UNKNOWN")
        if must_exist is False and existing is not None:
            raise ValidationError(f"material '{key}' already exists", code="MATERIAL.EXISTS")
        if existing is None:
            count = self.s.scalar(select(func.count()).select_from(MaterialRow).where(MaterialRow.project_id == pid))
            if (count or 0) >= MAX_MATERIALS_PER_PROJECT:
                raise ValidationError("material limit per project reached")
            row = MaterialRow(project_id=pid, key=key, name=data["name"], category=data.get("category", "mixture"),
                              version=1, data=data)
            self.s.add(row)
            self.s.flush()
            created = True
        else:
            row = existing
            row.version += 1
            row.name, row.category, row.data = data["name"], data.get("category", "mixture"), data
            created = False
        self.s.add(MaterialVersion(material_id=row.id, version=row.version, data=data, note=note[:500],
                                   actor=self.actor))
        audit(self.s, self.actor, "material.create" if created else "material.update", "material", key, pid,
              version=row.version, note=note)
        if commit:
            self.s.commit()
        return row, created

    def delete_material(self, pid: str, key: str) -> None:
        m = self.material(pid, key)
        audit(self.s, self.actor, "material.delete", "material", key, pid, last_version=m.version, snapshot=m.data)
        self.s.delete(m)
        self.s.commit()

    def versions(self, pid: str, key: str) -> list[MaterialVersion]:
        return list(self.material(pid, key).versions)

    def resolve(self, pid: str | None, key: str) -> dict[str, Any]:
        if not pid:
            raise ValidationError(f"material reference '{key}' requires a project_id", code="MATERIAL.NO_PROJECT")
        return self.material(pid, key).data

    def import_file(self, pid: str, filename: str, content: bytes) -> dict[str, Any]:
        name = filename.lower()
        issues: list[Any] = []
        if name.endswith(".json"):
            doc = json.loads(content.decode("utf-8"))
            docs = doc.get("materials", doc if isinstance(doc, list) else [doc])
            mats = []
            for d in docs:
                m, iss = material_from_dict(d, self.registry)
                mats.append(m)
                issues.extend(iss)
        elif name.endswith(".csv"):
            mats, issues = materials_from_rows(read_csv_rows(content), self.registry)
        elif name.endswith(".xlsx"):
            sheets = read_xlsx_sheets(content)
            main = sheets.get("materials") or next(iter(sheets.values()), [])
            mats, issues = materials_from_rows(main, self.registry, sheets.get("distillation"))
        else:
            raise ValidationError("unsupported file type (use .json, .csv or .xlsx)", code="IMPORT.FILE_TYPE")
        created = updated = 0
        for m in mats:
            _, was_new = self.upsert_material(pid, material_to_dict(m), f"imported from {filename[:100]}",
                                              commit=False)
            created += int(was_new)
            updated += int(not was_new)
        audit(self.s, self.actor, "material.import", "project", pid, pid, file=filename[:200], created=created,
              updated=updated)
        self.s.commit()
        return {"created": created, "updated": updated, "issues": [i.to_dict() for i in issues]}

    # ------------------------------------------------------------------ scenarios
    def scenarios(self, pid: str) -> list[ScenarioRow]:
        self.get(pid)
        return list(self.s.scalars(select(ScenarioRow).where(ScenarioRow.project_id == pid)
                                   .order_by(ScenarioRow.updated_at.desc())))

    def scenario(self, pid: str, sid: str) -> ScenarioRow:
        sc = self.s.get(ScenarioRow, sid)
        if sc is None or sc.project_id != pid:
            raise NotFoundError(f"scenario '{sid}' not found", code="SCENARIO.UNKNOWN")
        return sc

    def save_scenario(self, pid: str, name: str, kind: str, inp: dict[str, Any], sid: str | None = None
                      ) -> ScenarioRow:
        self.get(pid)
        if sid:
            sc = self.scenario(pid, sid)
            sc.name, sc.kind, sc.input = name, kind, jsonable(inp)
            action = "scenario.update"
        else:
            sc = ScenarioRow(project_id=pid, name=name, kind=kind, input=jsonable(inp))
            self.s.add(sc)
            self.s.flush()
            action = "scenario.create"
        audit(self.s, self.actor, action, "scenario", sc.id, pid, name=name, kind=kind)
        self.s.commit()
        return sc

    def delete_scenario(self, pid: str, sid: str) -> None:
        sc = self.scenario(pid, sid)
        audit(self.s, self.actor, "scenario.delete", "scenario", sid, pid, name=sc.name)
        self.s.delete(sc)
        self.s.commit()

    # ------------------------------------------------------------------ whole-project exchange
    def export(self, pid: str) -> dict[str, Any]:
        p = self.get(pid)
        return {"format": "apb-project", "format_version": 1, "engine_version": ENGINE_VERSION,
                "project": project_dict(p), "materials": [m.data for m in self.materials(pid)],
                "scenarios": [{"name": s.name, "kind": s.kind, "input": s.input} for s in self.scenarios(pid)]}

    def import_project(self, doc: dict[str, Any]) -> Project:
        if doc.get("format") != "apb-project":
            raise ValidationError("not an APB project file", code="IMPORT.FORMAT")
        info = doc.get("project", {})
        p = self.create(str(info.get("name", "Imported project"))[:200], str(info.get("description", ""))[:4000],
                        info.get("settings") or {})
        for m in doc.get("materials", []):
            self.upsert_material(p.id, m, "project import", commit=False)
        for sc in doc.get("scenarios", []):
            self.s.add(ScenarioRow(project_id=p.id, name=str(sc["name"])[:200], kind=sc["kind"],
                                   input=jsonable(sc["input"])))
        self.s.commit()
        return p

    def load_samples(self, pid: str) -> dict[str, int]:
        raw = raw_samples()
        n = 0
        for m in raw["materials"]:
            self.upsert_material(pid, m, "illustrative sample data", commit=False)
            n += 1
        k = 0
        for b in raw["blends"]:
            comps = [{"material_id": c["material"], "amount": c["amount"], "unit": c["unit"]} for c in b["components"]]
            inp = {"recipe": {"id": b["id"], "name": b["name"], "components": comps}, "spec_id": b.get("spec")}
            self.s.add(ScenarioRow(project_id=pid, name=b["name"], kind="blend", input=inp))
            k += 1
        self.s.add(ScenarioRow(project_id=pid, name=raw["network"]["name"], kind="balance",
                               input={"network": raw["network"]}))
        audit(self.s, self.actor, "samples.load", "project", pid, pid, materials=n, scenarios=k + 1)
        self.s.commit()
        return {"materials": n, "scenarios": k + 1}
