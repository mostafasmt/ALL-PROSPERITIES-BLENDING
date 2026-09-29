"""Calculation execution with history, reproducibility hashing and audit."""

from __future__ import annotations

import logging
import math
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from apb import ENGINE_VERSION
from apb.core.errors import APBError, NotFoundError
from apb_server.db import AuditEvent, CalculationRow
from apb_server.jsonutil import jsonable, sha256
from apb_server.services.handlers import HANDLERS, Ctx

log = logging.getLogger("apb.calc")


def audit(session: Session, actor: str, action: str, entity_type: str, entity_id: str,
          project_id: str | None = None, **details: Any) -> None:
    session.add(AuditEvent(actor=actor, action=action, entity_type=entity_type, entity_id=str(entity_id)[:128],
                           project_id=project_id, details=jsonable(details)))


class CalcService:
    def __init__(self, session: Session, ctx: Ctx, actor: str, record: bool = True) -> None:
        self.session, self.ctx, self.actor, self.record = session, ctx, actor, record

    def run(self, kind: str, payload: dict[str, Any], project_id: str | None = None) -> dict[str, Any]:
        canonical = jsonable(payload)
        h = sha256({"kind": kind, "input": canonical})
        t0 = time.perf_counter()
        error: APBError | None = None
        result = None
        try:
            result = jsonable(HANDLERS[kind](canonical, self.ctx))
        except APBError as exc:
            error = exc
        ms = (time.perf_counter() - t0) * 1000.0
        row = CalculationRow(project_id=project_id, kind=kind, input=canonical, input_hash=h, result=result,
                             status="ok" if error is None else "error",
                             error=None if error is None else f"{error.code}: {error}", engine_version=ENGINE_VERSION,
                             duration_ms=ms, actor=self.actor)
        if self.record:
            self.session.add(row)
            self.session.flush()
            audit(self.session, self.actor, "calculation.run", "calculation", row.id, project_id, kind=kind,
                  status=row.status, input_hash=h)
            self.session.commit()
        log.info("calculation", extra={"kind": kind, "duration_ms": round(ms, 2),
                                       "calculation_id": row.id if self.record else None})
        if error is not None:
            raise error
        return {"calculation_id": row.id if self.record else None, "kind": kind, "input_hash": h,
                "engine_version": ENGINE_VERSION, "duration_ms": ms, "result": result}

    def rerun(self, calc_id: str) -> dict[str, Any]:
        row = self.session.get(CalculationRow, calc_id)
        if row is None:
            raise NotFoundError(f"calculation '{calc_id}' not found", code="CALCULATION.UNKNOWN")
        if row.status != "ok":
            raise APBError("only successful calculations can be re-run", code="CALCULATION.NOT_RERUNNABLE")
        new = jsonable(HANDLERS[row.kind](row.input, self.ctx))
        diffs = diff(row.result, new)
        audit(self.session, self.actor, "calculation.rerun", "calculation", row.id, row.project_id,
              reproducible=not diffs, differences=len(diffs))
        self.session.commit()
        return {"calculation_id": row.id, "kind": row.kind, "input_hash": row.input_hash,
                "input_hash_verified": sha256({"kind": row.kind, "input": row.input}) == row.input_hash,
                "engine_version_original": row.engine_version, "engine_version_now": ENGINE_VERSION,
                "reproducible": not diffs, "differences": diffs[:50], "difference_count": len(diffs)}

    def list(self, project_id: str | None, kind: str | None, limit: int) -> list[CalculationRow]:
        q = select(CalculationRow).order_by(CalculationRow.created_at.desc()).limit(limit)
        if project_id:
            q = q.where(CalculationRow.project_id == project_id)
        if kind:
            q = q.where(CalculationRow.kind == kind)
        return list(self.session.scalars(q))


def diff(a: Any, b: Any, path: str = "$", rel: float = 1e-9, out: list[str] | None = None) -> list[str]:
    """Structural diff of two JSON values with a relative tolerance on numbers."""
    out = [] if out is None else out
    if isinstance(a, bool) or isinstance(b, bool) or not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b)):
                if k not in a or k not in b:
                    out.append(f"{path}.{k}: present in only one result")
                else:
                    diff(a[k], b[k], f"{path}.{k}", rel, out)
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                out.append(f"{path}: length {len(a)} != {len(b)}")
            for i, (x, y) in enumerate(zip(a, b, strict=False)):
                diff(x, y, f"{path}[{i}]", rel, out)
        elif a != b:
            out.append(f"{path}: {a!r} != {b!r}")
        return out
    if not math.isclose(float(a), float(b), rel_tol=rel, abs_tol=1e-12):
        out.append(f"{path}: {a!r} != {b!r}")
    return out
