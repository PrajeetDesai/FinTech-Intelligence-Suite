"""Builds the web application: security, error handling, project routes and the static frontend."""
from __future__ import annotations

import logging
import mimetypes
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from importlib import import_module
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DataError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.config import APP_NAME, APP_VERSION, get_settings
from backend.database.models import utc_now
from backend.database.session import create_tables, dispose_engine, session_scope
from backend.errors import AppError
from backend.jobs import runner

logger = logging.getLogger("fintech_suite")

# Windows can map .js to text/plain, and browsers refuse to run modules served that way.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("font/ttf", ".ttf")

_PAGE_POLICY = ("default-src 'self'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; "
                "form-action 'self'; frame-ancestors 'none'")
# The interactive API documentation is the only page that loads files from another site.
_DOCS_POLICY = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
                "frame-ancestors 'none'")


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    from backend.api.common import purge_old_uploads
    from backend.services.sample_service import seed_empty_projects

    get_settings().ensure_directories()
    create_tables()
    runner.start()
    with session_scope() as session:
        purge_old_uploads(session, utc_now() - timedelta(hours=24))
    seed_empty_projects()
    yield
    runner.stop()
    dispose_engine()


def _refuse_unknown_parameters(request: Request) -> None:
    """A misspelt filter must not be skipped silently: the answer would look filtered and be wrong."""
    if not request.query_params:
        return
    paths, address = request.app.openapi()["paths"], request.scope["route"].path_format
    route = paths.get(f"/api{address}", paths.get(address, {})).get(request.method.lower())
    if route is None:
        return
    known = {item["name"] for item in route.get("parameters", []) if item["in"] == "query"}
    unknown = sorted(set(request.query_params) - known)
    if unknown:
        choices = f"Known here: {', '.join(sorted(known))}." if known else "This address takes none."
        raise AppError(f"Unknown parameter: {', '.join(unknown)}. {choices}", 422)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=APP_NAME, version=APP_VERSION, lifespan=_lifespan, docs_url="/api/docs", redoc_url=None,
                  openapi_url="/api/openapi.json", dependencies=[Depends(_refuse_unknown_parameters)],
                  description="Local API of three independent projects. All demonstration data is synthetic.")
    _add_security(app, settings.host)
    _add_error_handlers(app)

    from backend.api.system import router as system_router

    app.include_router(system_router, prefix="/api")
    for name in settings.modules:  # a project that is switched off is never imported
        app.include_router(import_module(f"backend.api.{name}").router, prefix="/api")

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PATCH", "DELETE"], include_in_schema=False)
    def unknown_route(path: str) -> JSONResponse:
        return JSONResponse({"error": f"There is no API route named /api/{path}."}, status_code=404)

    app.mount("/", StaticFiles(directory=settings.frontend_dir, html=True), name="frontend")
    return app


def _add_security(app: FastAPI, host: str) -> None:
    @app.middleware("http")
    async def guard(request: Request, call_next) -> Response:
        # A page on another site must not be able to change anything here through the user's browser.
        origin = request.headers.get("origin")
        foreign = (origin and urlsplit(origin).netloc != request.headers.get("host")
                   or request.headers.get("sec-fetch-site") in ("cross-site", "same-site"))
        if request.method not in ("GET", "HEAD", "OPTIONS") and foreign:
            return JSONResponse({"error": "Requests from other sites are not accepted."}, status_code=403)
        response = await call_next(request)
        docs = request.url.path.startswith("/api/docs")
        response.headers["Content-Security-Policy"] = _DOCS_POLICY if docs else _PAGE_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif not request.url.path.startswith("/vendor/"):
            response.headers["Cache-Control"] = "no-cache"  # keep a copy, but check for a newer one
        return response

    # Refusing unknown host names stops DNS-rebinding attacks on a local server.
    allowed = {"127.0.0.1", "localhost", "[::1]", host}
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["*"] if host == "0.0.0.0" else sorted(allowed))


def _add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def known_problem(_request: Request, error: AppError) -> JSONResponse:
        return JSONResponse({"error": error.message}, status_code=error.status_code)

    @app.exception_handler(RequestValidationError)
    async def bad_input(_request: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0]
        where = " ".join(str(part) for part in first["loc"] if part not in ("body", "query", "path")).replace("_", " ")
        message = "This field is not known here" if first["type"] == "extra_forbidden" else first["msg"].removeprefix("Value error, ")
        return JSONResponse({"error": f"{where.capitalize()}: {message}" if where else message}, status_code=422)

    @app.exception_handler(OverflowError)
    @app.exception_handler(DataError)
    async def too_large(_request: Request, _error: Exception) -> JSONResponse:
        return JSONResponse({"error": "A number in this request is larger than the database can hold."}, status_code=422)

    @app.exception_handler(HTTPException)
    async def http_problem(_request: Request, error: HTTPException) -> JSONResponse:
        return JSONResponse({"error": str(error.detail)}, status_code=error.status_code)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, error: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=error)
        return JSONResponse({"error": "Something went wrong on the server. The details are in the server window."},
                            status_code=500)
