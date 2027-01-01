from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.contracts import Problem, Status, problem
from app.db import schema_ready

router = APIRouter(prefix="/api/v1")
ID_HEADER = {"X-Request-ID": {"schema": {"type": "string", "format": "uuid"}}}


@router.get("/health", operation_id="readHealth", responses={200: {"headers": ID_HEADER}})
def health(request: Request) -> Status:
    return Status(request_id=request.state.request_id)


@router.get(
    "/ready",
    operation_id="readReadiness",
    response_model=Status,
    responses={
        200: {"headers": ID_HEADER},
        503: {
            "description": "Dependency unavailable",
            "headers": ID_HEADER,
            "content": {"application/problem+json": {"schema": Problem.model_json_schema()}},
        },
    },
)
def ready(request: Request) -> Status | JSONResponse:
    if not schema_ready(request.app.state.database):
        return problem(request, 503, "Service unavailable", "The required storage is unavailable.")
    return Status(request_id=request.state.request_id)
