import json
import re
from hashlib import sha256
from time import time
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Connection, bindparam, text
from sqlalchemy.exc import IntegrityError

from app.telemetry.catalog import DEPENDENCIES
from app.telemetry.models import Batch, Environment, Log, Metric, Notice, Receipt, Span

DAY = 86400
WORKSPACE_LIMIT = 12000
GLOBAL_LIMIT = 60000


def services(env: Environment) -> list[str]:
    return list(DEPENDENCIES) if env == "commerce" else ["sentinel-api", "sentinel-web"]


def cleanup(db: Connection) -> None:
    db.execute(
        text(
            "DELETE FROM telemetry_events WHERE (workspace_id,event_id) IN "
            "(SELECT workspace_id,event_id FROM telemetry_events WHERE occurred_us<:cut "
            "ORDER BY occurred_us LIMIT 500)"
        ),
        {"cut": int((time() - 7 * DAY) * 1e6)},
    )
    db.execute(
        text(
            "DELETE FROM simulation_runs WHERE (workspace_id,id) IN "
            "(SELECT workspace_id,id FROM simulation_runs WHERE started<:cut LIMIT 32)"
        ),
        {"cut": int(time() - 7 * DAY)},
    )


def check_span_parents(db: Connection, wid: UUID, batch: Batch, env: Environment) -> None:
    graphs: dict[str, dict[str, str | None]] = {}
    for e in batch.events:
        if isinstance(e.payload, Span) and e.trace_id and e.span_id:
            graphs.setdefault(e.trace_id, {})[e.span_id] = e.payload.parent_span_id
    if not graphs:
        return
    rows = db.execute(
        text(
            "SELECT trace_id,span_id,document FROM telemetry_events WHERE "
            "workspace_id=:w AND environment_id=:env AND type='span' "
            "AND trace_id IN :ids LIMIT 1025"
        ).bindparams(bindparam("ids", expanding=True)),
        {"w": str(wid), "env": env, "ids": list(graphs)},
    ).all()
    if len(rows) > 1024:
        raise HTTPException(422)
    for row in rows:
        graphs[row.trace_id].setdefault(
            row.span_id, json.loads(row.document)["payload"]["parent_span_id"]
        )
    for graph in graphs.values():
        if len(graph) > 256:
            raise HTTPException(422)
        done: set[str] = set()
        for span in graph:
            path: set[str] = set()
            parent: str | None = span
            while parent is not None and parent in graph and parent not in done:
                if parent in path:
                    raise HTTPException(422)
                path.add(parent)
                parent = graph[parent]
            done.update(path)


def remaining_events(db: Connection, wid: UUID) -> int:
    count = db.scalar(
        text("SELECT count(*) FROM telemetry_events WHERE workspace_id=:w"), {"w": str(wid)}
    )
    return max(0, WORKSPACE_LIMIT - int(count or 0))


def total_events(db: Connection) -> int:
    # The tenant policy hides other workspaces. The global cap needs a count only.
    if db.dialect.name == "postgresql":
        return int(db.scalar(text("SELECT sentinel.event_count()")))
    return int(db.scalar(text("SELECT count(*) FROM telemetry_events")))


def ingest(db: Connection, wid: UUID, batch: Batch, env: Environment) -> Receipt:
    now = int(time())
    incoming = []
    seen: dict[str, str] = {}
    duplicates = 0
    for e in batch.events:
        if e.workspace_id != wid or e.environment_id != env or e.service_id not in services(env):
            raise HTTPException(404)
        if env == "application" and (e.run_id is not None or e.payload.type == "fault"):
            raise HTTPException(422)
        stamp = int(e.occurred_at.timestamp() * 1000000)
        if not (now - 7 * DAY) * 1000000 <= stamp <= (now + 300) * 1000000:
            raise HTTPException(422)
        doc = json.dumps(e.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        key = str(e.event_id)
        digest = sha256(doc.encode()).hexdigest()
        if key in seen:
            if seen[key] != digest:
                raise HTTPException(409)
            duplicates += 1
            continue
        seen[key] = digest
        p = e.payload
        incoming.append(
            dict(
                w=str(wid),
                id=key,
                run=str(e.run_id) if e.run_id else None,
                template=re.sub(r"\b(?:[0-9a-f]{8,}|\d+)\b", "<value>", p.message.lower())
                if isinstance(p, Log)
                else None,
                parent=p.parent_span_id if isinstance(p, Span) else None,
                span_us=round(p.duration_ms * 1000) if isinstance(p, Span) else None,
                span_status=p.status if isinstance(p, Span) else None,
                env=env,
                s=e.service_id,
                us=stamp,
                at=now,
                kind=p.type,
                sev=e.severity,
                tr=e.trace_id,
                sp=e.span_id,
                metric=p.name if isinstance(p, Metric) else None,
                value=p.value if isinstance(p, Metric) else None,
                msg=p.message if isinstance(p, (Log, Notice)) else None,
                doc=doc,
                digest=digest,
            )
        )

    existing: dict[str, str] = dict(
        db.execute(
            text(
                "SELECT event_id,digest FROM telemetry_events "
                "WHERE workspace_id=:w AND event_id IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"w": str(wid), "ids": list(seen)},
        ).all()
    )
    if any(seen[key] != value for key, value in existing.items()):
        raise HTTPException(409)
    rows = [r for r in incoming if r["id"] not in existing]
    if rows:
        if len(rows) > remaining_events(db, wid):
            raise HTTPException(429, headers={"X-Incident-Reason": "telemetry_workspace"})
        total = total_events(db)
        if total + len(rows) > GLOBAL_LIMIT:
            raise HTTPException(429, headers={"X-Incident-Reason": "telemetry_storage"})
        check_span_parents(db, wid, batch, env)
        registry = [
            dict(w=str(wid), env=env, s=s) for s in sorted({e.service_id for e in batch.events})
        ]
        try:
            if db.dialect.name == "postgresql":
                # One bound batch for each target. Keep the canonical document
                # and its digest as strings, preserving the original event bytes.
                db.execute(
                    text(
                        "INSERT INTO telemetry_services (workspace_id,environment_id,service_id) "
                        "SELECT :w,:env,unnest(CAST(:ids AS text[])) ON CONFLICT DO NOTHING"
                    ),
                    {"w": str(wid), "env": env, "ids": [row["s"] for row in registry]},
                )
                db.execute(
                    text(
                        "INSERT INTO telemetry_events (workspace_id,event_id,environment_id,"
                        "service_id,occurred_us,received_at,type,severity,trace_id,span_id,"
                        "metric,value,message,document,digest,run_id,template,"
                        "span_parent,span_us,span_status) "
                        "SELECT w,id,env,s,us,at,kind,sev,tr,sp,metric,value,msg,doc,digest,"
                        "run,template,parent,span_us,span_status "
                        "FROM json_to_recordset(CAST(:batch AS json)) AS e("
                        "w text,id text,env text,s text,us bigint,at bigint,kind text,sev text,"
                        "tr text,sp text,metric text,value double precision,msg text,doc text,"
                        "digest text,run text,template text,parent text,"
                        "span_us bigint,span_status text)"
                    ),
                    {"batch": json.dumps(rows, allow_nan=False, separators=(",", ":"))},
                )
            else:
                db.execute(
                    text(
                        "INSERT INTO telemetry_services (workspace_id,environment_id,service_id) "
                        "VALUES (:w,:env,:s) ON CONFLICT DO NOTHING"
                    ),
                    registry,
                )
                db.execute(
                    text(
                        "INSERT INTO telemetry_events (workspace_id,event_id,environment_id,"
                        "service_id,occurred_us,received_at,type,severity,trace_id,span_id,"
                        "metric,value,message,document,digest,run_id,template,"
                        "span_parent,span_us,span_status) VALUES "
                        "(:w,:id,:env,:s,:us,:at,:kind,:sev,:tr,:sp,:metric,:value,:msg,"
                        ":doc,:digest,:run,:template,:parent,:span_us,:span_status)"
                    ),
                    rows,
                )
        except IntegrityError:
            raise HTTPException(409) from None
    return Receipt(accepted=len(rows), duplicates=duplicates + len(existing))
