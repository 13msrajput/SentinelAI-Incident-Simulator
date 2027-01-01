import asyncio
import json
import logging
import math
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from http import HTTPStatus
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException

from app.api.v1.detection import router as detection_router
from app.api.v1.identity import router as identity_router
from app.api.v1.incidents import router as incident_router
from app.api.v1.investigation import router as investigation_router
from app.api.v1.knowledge import router as knowledge_router
from app.api.v1.prediction import router as prediction_router
from app.api.v1.probes import router
from app.api.v1.remediation import router as remediation_router
from app.api.v1.reports import router as report_router
from app.api.v1.telemetry import router as telemetry_router
from app.config import Settings
from app.contracts import problem
from app.db import create_db, schema_ready
from app.detection.artifact import active
from app.identity.access import maintain, transaction
from app.identity.limits import Limits, shared_window
from app.identity.provider import Provider
from app.prediction.registry import CANDIDATE, DEFAULT, load
from app.telemetry.storage import cleanup as clean_telemetry

log = logging.getLogger("sentinel.requests")
log.setLevel(logging.INFO)
if not log.handlers:
    log.addHandler(logging.StreamHandler())


def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return fields


def bounded(value: object, depth: int = 0) -> bool:
    if depth > 32:
        return False
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(bounded(item, depth + 1) for item in value.values())
    if isinstance(value, list):
        return all(bounded(item, depth + 1) for item in value)
    if isinstance(value, str):
        value.encode("utf-8")
    return True


def valid_json(raw: bytes) -> bool:
    # Check the bounded wire document before framework decoding loses duplicate keys.
    try:
        return bounded(json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields))
    except (ValueError, RecursionError):
        return False


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.load()
    database = create_db(settings.database)
    provider = Provider(settings.provider, None)
    limits = Limits()

    def sweep() -> None:
        if schema_ready(database):
            with transaction(database, purpose="maintenance") as db:
                clean_telemetry(db)
                maintain(db)

    async def cleanup() -> None:
        while True:
            try:
                await asyncio.to_thread(sweep)
            except HTTPException:
                log.warning('{"event":"identity.cleanup.deferred"}')
            await asyncio.sleep(60)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if active() is None:
            log.warning('{"event":"detection.artifact.unavailable"}')
        for version in (DEFAULT, CANDIDATE):
            if load(version) is None:
                log.warning('{"event":"prediction.artifact.unavailable"}')
        task = asyncio.create_task(cleanup())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            provider.close()
            database.dispose()

    api = FastAPI(
        title="SentinelAI",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
        redirect_slashes=False,
    )
    api.state.database = database
    api.state.local_inference = settings.local_inference
    api.state.provider = provider
    api.include_router(router)
    api.include_router(identity_router)
    api.include_router(telemetry_router)
    api.include_router(detection_router)
    api.include_router(investigation_router)
    api.include_router(incident_router)
    api.include_router(knowledge_router)
    api.include_router(report_router)
    api.include_router(prediction_router)
    api.include_router(remediation_router)

    @api.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        response = problem(
            request,
            exc.status_code,
            HTTPStatus(exc.status_code).phrase,
            "This operation is unavailable.",
        )
        if exc.headers and "Allow" in exc.headers:
            response.headers["Allow"] = exc.headers["Allow"]
        if exc.headers and "X-Incident-Reason" in exc.headers:
            response.headers["X-Incident-Reason"] = exc.headers["X-Incident-Reason"]
        if exc.status_code == 429 and response.headers.get("X-Incident-Reason") not in {
            "investigation_storage",
            "telemetry_workspace",
            "telemetry_storage",
            "simulation_runs",
        }:
            response.headers["Retry-After"] = (exc.headers or {}).get("Retry-After", "60")
        return response

    @api.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> Response:
        detail = "Check the request parameters."
        for error in exc.errors()[:10]:
            loc = error.get("loc", ())
            if len(loc) >= 3 and loc[:2] == ("body", "events") and isinstance(loc[2], int):
                detail = f"Invalid event at zero-based index {loc[2]}."
                break
        return problem(request, 422, "Invalid request", detail)

    exposed = ["X-Request-ID", "X-Incident-Reason", "Retry-After"]
    api.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.origins),
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=exposed,
    )

    @api.middleware("http")
    async def boundary(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = uuid4()
        start = perf_counter()
        response: Response
        origin = request.headers.get("origin")
        try:
            size = request.headers.get("content-length", "0")
            path = request.url.path
            probe = path in {"/api/v1/health", "/api/v1/ready"}
            body_allowed = request.method in {"POST", "PATCH"} and not probe
            guest_entry = path == "/api/v1/demo-sessions" and request.method == "POST"
            workspace_path = re.fullmatch(r"/api/v1/workspaces/[0-9a-fA-F-]{36}/(.+)", path)
            resource = workspace_path.group(1) if workspace_path else ""
            bulk = request.method == "POST" and resource in {
                "telemetry/batches",
                "telemetry/imports",
                "telemetry/span-adapter",
            }
            bucket = "guest" if guest_entry else "ingest" if bulk else "account"
            investigation = (
                re.fullmatch(
                    r"investigation(?:/traces(?:/[a-f0-9]{32})?|/impact/[a-z][a-z0-9_.-]{0,47}"
                    r"|/evidence/[0-9a-fA-F-]{36})?",
                    resource,
                )
                is not None
            )
            filtered = request.method == "GET" and (
                investigation
                or re.fullmatch(
                    r"environments/(?:commerce|application)/incidents(?:/[0-9a-fA-F-]{36}/timeline)?",
                    resource,
                )
                or resource
                in {
                    "overview",
                    "metrics",
                    "logs",
                    "traces",
                    "telemetry/export",
                    "telemetry/catalog",
                    "detection/timeline",
                    "predictions",
                    "models",
                }
            )
            if any(
                len(request.headers.getlist(key)) > 1
                for key in (
                    "host",
                    "authorization",
                    "origin",
                    "content-length",
                    "content-type",
                )
            ):
                response = problem(request, 400, "Invalid headers", "Use a single header value.")
            elif (
                request.headers.get("host") != settings.host
                if settings.host
                else request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
            ):
                response = problem(request, 400, "Invalid host", "Use the configured host.")
            elif (
                request.headers.get("transfer-encoding")
                or not size.isascii()
                or not size.isdecimal()
                or len(size) > 8
                or int(size)
                > (
                    262144
                    if bulk
                    else 16384
                    if resource == "runbooks" and request.method == "POST"
                    else 4096
                    if body_allowed
                    else 0
                )
            ):
                response = problem(
                    request, 413, "Body unsupported", "Request exceeds the operation's size limit."
                )
            elif (
                origin
                and origin not in settings.origins
                and (settings.host or request.method not in {"GET", "HEAD"})
            ):
                response = problem(request, 403, "Access denied", "Browser origin is unavailable.")
            elif (
                int(size)
                and request.headers.get("content-type", "").split(";")[0] != "application/json"
            ):
                response = problem(request, 415, "Unsupported media type", "Use a JSON request.")
            elif (
                request.method != "OPTIONS"
                and request.url.query
                and (
                    not filtered
                    or len(request.url.query) > 1024
                    or len(request.query_params.multi_items()) != len(request.query_params)
                )
            ):
                response = problem(request, 422, "Invalid request", "Check the query parameters.")
            elif (
                not probe
                and request.method != "OPTIONS"
                and (
                    delay := limits.admit(
                        request.client.host if request.client else "local",
                        bucket,
                        5 if guest_entry else 30 if bulk else 120,
                    )
                )
            ):
                response = problem(request, 429, "Too many requests", "Wait before retrying.")
                response.headers["Retry-After"] = str(delay)
                response.headers["X-Incident-Reason"] = "request_rate"
            elif int(size) and not valid_json(await request.body()):
                response = problem(request, 422, "Invalid request", "Check the JSON document.")
            elif (
                settings.host
                and not probe
                and request.method != "OPTIONS"
                and (wait := await asyncio.to_thread(shared_window, database, bucket))
            ):
                if wait < 0:
                    response = problem(request, 503, "Unavailable", "Admission unavailable.")
                else:
                    response = problem(request, 429, "Too many requests", "Wait before retrying.")
                    response.headers["Retry-After"] = str(wait)
                    response.headers["X-Incident-Reason"] = "request_rate"
            else:
                response = await call_next(request)
        except Exception:
            # The boundary deliberately omits exception text, raw paths and supplied values.
            response = problem(
                request, 500, "Internal error", "The request could not be completed."
            )
        request_id = str(request.state.request_id)
        # Early denials also need readable retry guidance for the allowlisted UI.
        if origin in settings.origins and "Access-Control-Allow-Origin" not in response.headers:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Expose-Headers"] = ", ".join(exposed)
            response.headers.add_vary_header("Origin")
        response.headers.update(
            {
                "X-Request-ID": request_id,
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": (
                    "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
                ),
            }
        )
        route = request.scope.get("route")
        log.info(
            json.dumps(
                {
                    "request_id": request_id,
                    "actor_id": None if settings.host else getattr(request.state, "actor_id", None),
                    "workspace_id": None
                    if settings.host
                    else getattr(request.state, "workspace_id", None),
                    "event": "access.denied"
                    if response.status_code in {401, 403, 404}
                    else "request.completed",
                    "route": getattr(route, "path", "unmatched"),
                    "method": request.method
                    if request.method in {"GET", "HEAD", "POST", "OPTIONS", "PATCH", "DELETE"}
                    else "other",
                    "status": response.status_code,
                    **(
                        {"limit": response.headers.get("X-Incident-Reason")}
                        if response.status_code == 429
                        else {}
                    ),
                    "elapsed_ms": round((perf_counter() - start) * 1000, 2),
                }
            )
        )
        return response

    return api


app = create_app()
