"""Calculation history, reproducibility re-runs and the audit log."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from apb.core.errors import NotFoundError
from apb_server.db import AuditEvent, CalculationRow
from apb_server.deps import calcs, session
from apb_server.services.calc_service import CalcService

router = APIRouter(tags=["history"])


def _summary(r: CalculationRow) -> dict[str, Any]:
    return {"id": r.id, "project_id": r.project_id, "kind": r.kind, "status": r.status, "error": r.error,
            "input_hash": r.input_hash, "engine_version": r.engine_version, "duration_ms": r.duration_ms,
            "actor": r.actor, "created_at": r.created_at.isoformat()}


@router.get("/calculations")
def list_calculations(project_id: str | None = None, kind: str | None = None,
                      limit: int = Query(50, ge=1, le=500), svc: CalcService = Depends(calcs)) -> list[dict[str, Any]]:
    return [_summary(r) for r in svc.list(project_id, kind, limit)]


@router.get("/calculations/{calc_id}")
def get_calculation(calc_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    r = s.get(CalculationRow, calc_id)
    if r is None:
        raise NotFoundError(f"calculation '{calc_id}' not found", code="CALCULATION.UNKNOWN")
    return {**_summary(r), "input": r.input, "result": r.result}


@router.post("/calculations/{calc_id}/rerun")
def rerun(calc_id: str, svc: CalcService = Depends(calcs)) -> dict[str, Any]:
    return svc.rerun(calc_id)


@router.get("/audit")
def audit_log(project_id: str | None = None, limit: int = Query(100, ge=1, le=1000),
              s: Session = Depends(session)) -> list[dict[str, Any]]:
    q = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    if project_id:
        q = q.where(AuditEvent.project_id == project_id)
    return [{"id": e.id, "ts": e.ts.isoformat(), "actor": e.actor, "action": e.action, "entity_type": e.entity_type,
             "entity_id": e.entity_id, "project_id": e.project_id, "details": e.details} for e in s.scalars(q)]
