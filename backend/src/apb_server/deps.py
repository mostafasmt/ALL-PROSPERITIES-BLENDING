"""FastAPI dependencies."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from apb.blending.engine import BlendEngine
from apb.plugins import Environment
from apb.properties.registry import PropertyRegistry
from apb.thermo.components import ComponentDB
from apb_server.db import Database
from apb_server.services.calc_service import CalcService
from apb_server.services.catalog_service import CatalogService
from apb_server.services.handlers import Ctx
from apb_server.services.project_service import ProjectService
from apb_server.settings import Settings

_ACTOR = re.compile(r"[^A-Za-z0-9_.@\- ]")


@dataclass
class AppState:
    settings: Settings
    db: Database
    env: Environment
    components: ComponentDB

    @property
    def registry(self) -> PropertyRegistry:
        return self.env.properties

    @property
    def engine(self) -> BlendEngine:
        return self.env.engine

    @property
    def ctx(self) -> Ctx:
        return Ctx(self.registry, self.engine, self.components)


def state(request: Request) -> AppState:
    return request.app.state.apb


def session(st: AppState = Depends(state)) -> Iterator[Session]:
    yield from st.db.session()


def actor(st: AppState = Depends(state), x_apb_user: str | None = Header(default=None)) -> str:
    """Phase 1 is single-tenant: the actor is taken from X-APB-User (sanitised) for the audit trail."""
    if not x_apb_user:
        return st.settings.default_actor
    return _ACTOR.sub("", x_apb_user)[:64] or st.settings.default_actor


def projects(s: Session = Depends(session), st: AppState = Depends(state), who: str = Depends(actor)) -> ProjectService:
    return ProjectService(s, st.registry, who)


def calcs(s: Session = Depends(session), st: AppState = Depends(state), who: str = Depends(actor)) -> CalcService:
    return CalcService(s, st.ctx, who, st.settings.record_history)


def catalog(s: Session = Depends(session), st: AppState = Depends(state), who: str = Depends(actor)) -> CatalogService:
    return CatalogService(s, st.env, who)
