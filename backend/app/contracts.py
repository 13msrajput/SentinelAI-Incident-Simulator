from typing import Literal
from uuid import UUID

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict


class Status(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ok"] = "ok"
    request_id: UUID


class Problem(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str
    request_id: UUID


def problem(request: Request, status: int, title: str, detail: str) -> JSONResponse:
    request_id = request.state.request_id
    body = Problem(
        title=title,
        status=status,
        detail=detail,
        instance=f"urn:uuid:{request_id}",
        request_id=request_id,
    )
    return JSONResponse(
        body.model_dump(mode="json"), status_code=status, media_type="application/problem+json"
    )
