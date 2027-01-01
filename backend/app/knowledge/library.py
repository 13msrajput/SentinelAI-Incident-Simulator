import json
from time import time
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import Connection, text

from app.identity.access import Access
from app.knowledge.retrieval import Document, Hit, Passage, checksum, chunks, rank
from app.knowledge.templates import examples
from app.telemetry.models import Model, Name
from app.telemetry.storage import services


class Edition(Model):
    id: str
    version: int
    created: int
    archived: bool
    source: str
    digest: str
    document: Document


class Card(Model):
    id: str
    version: int
    title: str
    service: str
    archived: bool
    source: str


class Search(Model):
    query: str = Field(default="", max_length=160)
    service: Name | None = None
    category: str | None = Field(default=None, max_length=24)
    k: int = Field(default=3, ge=1, le=5)


def passages(edition: Edition, parts: list[Passage]) -> list[Hit]:
    return [
        Hit(
            **p.model_dump(),
            doc_id=edition.id,
            title=edition.document.title,
            service=edition.document.service,
            version=edition.version,
        )
        for p in parts
    ]


# Only original public simulator text is shared. Tenant material stays request-local.
TEMPLATES = {
    key: Edition(
        id=key,
        version=1,
        created=1797206400,
        archived=False,
        source="Simulator library",
        digest=checksum(doc.body),
        document=doc,
    )
    for key, doc in examples().items()
}
TEMPLATE_INDEX = {key: passages(e, chunks(e.document.body)) for key, e in TEMPLATES.items()}
COLUMNS = "id,version,created,archived,digest,document"


def current(
    db: Connection, wid: UUID, service: str | None = None, active: bool = False
) -> list[Edition]:
    templates = [e for e in TEMPLATES.values() if service is None or e.document.service == service]
    where = "workspace_id=:w AND current" + (" AND NOT archived" if active else "")
    if service is not None:
        where += " AND service=:service"
    rows = db.execute(
        text(f"SELECT {COLUMNS} FROM runbook_versions WHERE {where} ORDER BY id LIMIT 32"),
        {"w": str(wid), "service": service},
    ).mappings()
    return templates + [
        Edition(
            **{**row, "document": Document.model_validate_json(row["document"])}, source="Workspace"
        )
        for row in rows
    ]


def edition(db: Connection, wid: UUID, key: UUID, version: int) -> Edition:
    template = TEMPLATES.get(str(key))
    if template and version == 1:
        return template
    row = (
        db.execute(
            text(
                f"SELECT {COLUMNS} FROM runbook_versions WHERE workspace_id=:w AND "
                "id=:key AND version=:v"
            ),
            {"w": str(wid), "key": str(key), "v": version},
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404)
    return Edition(
        **{**row, "document": Document.model_validate_json(row["document"])}, source="Workspace"
    )


def search(db: Connection, wid: UUID, f: Search) -> list[Hit]:
    items = [
        p
        for key, group in TEMPLATE_INDEX.items()
        if (f.service is None or group[0].service == f.service)
        and (f.category is None or TEMPLATES[key].document.category == f.category)
        for p in group
    ]
    where = "workspace_id=:w AND current AND NOT archived"
    if f.service:
        where += " AND service=:service"
    rows = db.execute(
        text(f"SELECT {COLUMNS},passages FROM runbook_versions WHERE {where} LIMIT 32"),
        {"w": str(wid), "service": f.service},
    ).mappings()
    for row in rows:
        doc = Document.model_validate_json(row["document"])
        if f.category and doc.category != f.category:
            continue
        if checksum(doc.body) != row["digest"]:
            raise HTTPException(503)
        parts = chunks(doc.body)
        # Reject inconsistent index data instead of silently citing inaccurate offsets.
        if row["passages"] != json.dumps([p.model_dump() for p in parts], separators=(",", ":")):
            raise HTTPException(503)
        items.extend(
            Hit(
                **p.model_dump(),
                doc_id=row["id"],
                version=row["version"],
                title=doc.title,
                service=doc.service,
            )
            for p in parts
        )
    return rank(items, f.query, f.k)


def save(
    access: Access, wid: UUID, key: UUID, previous: int, doc: Document, archived: bool
) -> Edition:
    if access.workspace(wid).role in {"viewer", "demo"}:
        raise HTTPException(403)
    if str(key) in TEMPLATES or doc.service not in services("commerce") + services("application"):
        raise HTTPException(422)
    p = dict(w=str(wid), key=str(key), previous=previous)
    head = access.db.execute(
        text(
            "SELECT version,archived,document FROM runbook_versions WHERE "
            "workspace_id=:w AND id=:key AND current"
        ),
        p,
    ).first()
    if (
        head
        and head.version == previous + 1
        and bool(head.archived) == archived
        and Document.model_validate_json(head.document) == doc
    ):
        return edition(access.db, wid, key, head.version)
    if previous and head is None:
        raise HTTPException(404)
    if (head.version if head else 0) != previous:
        raise HTTPException(412)
    if head and head.archived:
        raise HTTPException(409)
    # Reserve the last revision for archival even after the edit quota is reached.
    if previous >= (16 if archived else 15) or (
        not previous
        and access.db.scalar(
            text("SELECT count(*) FROM runbook_versions WHERE workspace_id=:w AND current"), p
        )
        >= 32
    ):
        raise HTTPException(429)
    if head:
        updated = access.db.execute(
            text(
                "UPDATE runbook_versions SET current=false WHERE workspace_id=:w "
                "AND id=:key AND current AND version=:previous"
            ),
            p,
        )
        if updated.rowcount != 1:
            raise HTTPException(412)
    data = doc.model_dump_json()
    access.db.execute(
        text(
            "INSERT INTO runbook_versions(workspace_id,id,version,current,archived,"
            "service,created,digest,document,passages) VALUES(:w,:key,:v,true,:a,:s,"
            ":at,:digest,:doc,:parts)"
        ),
        {
            **p,
            "v": previous + 1,
            "a": archived,
            "s": doc.service,
            "at": int(time()),
            "digest": checksum(doc.body),
            "doc": data,
            "parts": json.dumps([x.model_dump() for x in chunks(doc.body)], separators=(",", ":")),
        },
    )
    access.event("runbook.archived" if archived else "runbook.revised", wid, key)
    return edition(access.db, wid, key, previous + 1)
