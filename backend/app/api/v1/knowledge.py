from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import Field

from app.api.v1.investigation import capacity, deadline
from app.identity.access import Authorized
from app.knowledge.library import Card, Edition, Search, current, edition, save, search
from app.knowledge.retrieval import Document, Hit
from app.telemetry.models import Model

router = APIRouter(
    prefix="/api/v1/workspaces/{wid}/runbooks",
    dependencies=[Depends(capacity, scope="function"), Depends(deadline, scope="function")],
)


class Revision(Model):
    id: UUID
    previous: int = Field(ge=0, le=16)
    document: Document


@router.get("")
def library(wid: UUID, access: Authorized) -> list[Card]:
    access.workspace(wid)
    return [
        Card(
            id=e.id,
            version=e.version,
            title=e.document.title,
            service=e.document.service,
            archived=e.archived,
            source=e.source,
        )
        for e in sorted(current(access.db, wid), key=lambda e: e.document.title)
    ]


@router.post("/search")
def retrieve(wid: UUID, access: Authorized, body: Search) -> list[Hit]:
    access.workspace(wid)
    return search(access.db, wid, body)


@router.post("")
def revise(wid: UUID, access: Authorized, body: Revision) -> Edition:
    return save(access, wid, body.id, body.previous, body.document, False)


@router.get("/{key}/{version}")
def read(
    wid: UUID, key: UUID, version: Annotated[int, Path(ge=1, le=16)], access: Authorized
) -> Edition:
    access.workspace(wid)
    return edition(access.db, wid, key, version)


class Archive(Model):
    previous: int = Field(ge=1, le=16)


@router.post("/{key}/archive")
def archive(wid: UUID, key: UUID, access: Authorized, body: Archive) -> Edition:
    if access.workspace(wid).role in {"viewer", "demo"}:
        raise HTTPException(403)
    prior = edition(access.db, wid, key, body.previous)
    return save(access, wid, key, body.previous, prior.document, True)
