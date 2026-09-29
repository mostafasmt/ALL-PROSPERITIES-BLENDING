"""Application factory.

Run:  uvicorn apb_server.main:app --reload
OpenAPI documentation is served at /api/docs (Swagger UI) and /api/openapi.json.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from apb import ENGINE_VERSION
from apb.core.errors import APBError, NotFoundError
from apb.plugins import build_environment
from apb.thermo.components import default_db
from apb_server import migrate
from apb_server.db import Database, Project
from apb_server.deps import AppState
from apb_server.logging_config import configure_logging, request_id
from apb_server.routers import calc, catalog, export, history, meta, projects
from apb_server.services.catalog_service import CatalogService
from apb_server.services.project_service import ProjectService
from apb_server.settings import Settings, get_settings

log = logging.getLogger("apb.http")
API = "/api/v1"
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                               "script-src 'self'; connect-src 'self'; frame-ancestors 'none'",
}


def _seed(state: AppState) -> None:
    with state.db.sessionmaker() as s:
        if s.scalar(select(func.count()).select_from(Project)):
            return
        svc = ProjectService(s, state.registry, "system")
        p = svc.create("Demo refinery (illustrative data)",
                       "Sample project with ILLUSTRATIVE, non-measured data for exploring the application.")
        svc.load_samples(p.id)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    env = build_environment()
    state = AppState(settings, Database(settings.database_url), env, default_db())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        migrate.upgrade(state.db.engine)
        with state.db.sessionmaker() as s:
            stats = CatalogService(s, env, "system").sync()
        log.info("catalog synchronised", extra={"catalog": stats, "plugins": len(env.plugins)})
        if settings.seed_demo_project:
            _seed(state)
        yield

    app = FastAPI(title="APB - All-Properties Blending API", version=ENGINE_VERSION, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url="/api/redoc", openapi_url="/api/openapi.json",
                  description="Chemical & refinery property blending, distillation, reaction and balance engine. "
                              "Every result carries method, quality, confidence, uncertainty, assumptions and "
                              "warnings.")
    app.state.apb = state
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type", "X-APB-User"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = request.headers.get("X-Request-ID", "")[:64] or uuid.uuid4().hex
        token = request_id.set(rid)
        t0 = time.perf_counter()
        try:
            try:
                length = int(request.headers.get("content-length") or 0)
            except ValueError:
                length = 0
            if length > settings.max_upload_mb * 1024 * 1024 * 1.1:
                response = JSONResponse({"error": {"code": "REQUEST.TOO_LARGE", "message": "request body too large"}},
                                        status_code=413)
            else:
                response = await call_next(request)
            response.headers["X-Request-ID"] = rid
            for k, v in SECURITY_HEADERS.items():
                response.headers.setdefault(k, v)
            log.info("request", extra={"path": request.url.path, "method": request.method,
                                       "status": response.status_code,
                                       "duration_ms": round((time.perf_counter() - t0) * 1000, 2)})
            return response
        finally:
            request_id.reset(token)

    @app.exception_handler(APBError)
    async def apb_error(request: Request, exc: APBError) -> JSONResponse:
        code = 404 if isinstance(exc, NotFoundError) else 422
        return JSONResponse({"error": {"code": exc.code, "message": str(exc), "context": _safe(exc.context)}},
                            status_code=code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errs = [{"loc": [str(x) for x in e.get("loc", [])], "msg": e.get("msg"), "type": e.get("type")}
                for e in exc.errors()[:50]]
        return JSONResponse({"error": {"code": "REQUEST.INVALID", "message": "request validation failed",
                                       "details": errs}}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error")
        return JSONResponse({"error": {"code": "INTERNAL", "message": "internal server error",
                                       "request_id": request_id.get()}}, status_code=500)

    for r in (meta.router, catalog.router, projects.router, calc.router, history.router, export.router):
        app.include_router(r, prefix=API)

    if settings.static_dir is not None and settings.static_dir.exists():
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="ui")
    return app


def _safe(ctx: dict) -> dict:
    from apb_server.jsonutil import jsonable
    return jsonable({k: v for k, v in ctx.items() if k not in ("snapshot",)})


app = create_app()
