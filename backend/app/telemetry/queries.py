import base64
import json
from hashlib import sha256
from time import time
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Connection, text

from app.telemetry.models import (
    Event,
    ExportFilters,
    Filters,
    LogContext,
    LogFilters,
    Overview,
    Page,
    Point,
)
from app.telemetry.storage import services

Params = dict[str, object]


def selection(wid: UUID, filters: Filters, end: int) -> tuple[str, Params]:
    if filters.service_id and filters.service_id not in services(filters.environment_id):
        raise HTTPException(404)
    scope = "workspace_id=:w AND environment_id=:env AND occurred_us>=:lo AND occurred_us<:hi"
    params: Params = {
        "w": str(wid),
        "env": filters.environment_id,
        "hi": end,
        "lo": max(end - filters.minutes * 60 * 1000000, int((time() - 7 * 86400) * 1e6)),
    }
    if filters.run_id:
        scope += " AND run_id=:run"
        params["run"] = str(filters.run_id)
    if filters.service_id:
        scope += " AND service_id=:s"
        params["s"] = filters.service_id
    return scope, params


def window_end(db: Connection, wid: UUID, filters: Filters) -> int:
    # Controls can advance virtual time ahead of wall time. Anchor recent windows on either clock.
    scope = "workspace_id=:w AND environment_id=:env"
    params = {"w": str(wid), "env": filters.environment_id}
    if filters.run_id:
        scope += " AND run_id=:run"
        params["run"] = str(filters.run_id)
    newest = db.scalar(text("SELECT MAX(occurred_us) FROM telemetry_events WHERE " + scope), params)
    if (
        filters.run_id
        and newest is not None
        and db.scalar(
            text("SELECT state FROM simulation_runs WHERE workspace_id=:w AND id=:run"), params
        )
        == "running"
    ):
        return int(newest) + 1
    return max(int(time() * 1e6), int(newest or 0) + 1)


def overview(db: Connection, wid: UUID, filters: Filters) -> Overview:
    scope, params = selection(wid, filters, window_end(db, wid, filters))
    seconds = max(5, filters.minutes)
    params["width"] = seconds * 1000000
    rows = db.execute(
        text(
            "SELECT CAST(occurred_us/:width AS BIGINT) AS bucket,service_id,metric,"
            "COUNT(*) AS samples,SUM(value) AS total,AVG(value) AS mean "
            "FROM telemetry_events WHERE "
            + scope
            + " AND type='metric' GROUP BY bucket,service_id,metric "
            "ORDER BY bucket,service_id,metric"
        ),
        params,
    ).mappings()
    points: dict[tuple[int, str], Point] = {}
    for r in rows:
        key = (r["bucket"] * seconds, r["service_id"])
        if key not in points:
            points[key] = Point(at=key[0], service_id=key[1], measures={})
        if r["metric"] == "request_count":
            points[key].measures["request_rate"] = r["total"] / (5 * r["samples"])
        points[key].measures[r["metric"]] = (
            r["total"] if r["metric"].endswith("_count") else r["mean"]
        )
    health = {
        r.service_id: r.message
        for r in db.execute(
            text(
                "SELECT service_id,message FROM (SELECT service_id,message,ROW_NUMBER() OVER "
                "(PARTITION BY service_id ORDER BY occurred_us DESC,event_id DESC) AS n "
                "FROM telemetry_events WHERE " + scope + " AND type='health') h WHERE n=1"
            ),
            params,
        )
    }
    stamp, received = db.execute(
        text("SELECT MAX(occurred_us), MAX(received_at) FROM telemetry_events WHERE " + scope),
        params,
    ).one()
    return Overview(
        items=list(points.values()),
        latest_us=stamp,
        latest_received_at=received,
        health=health,
        bucket_seconds=seconds,
    )


def log_context(db: Connection, wid: UUID, event_id: UUID) -> LogContext:
    row = (
        db.execute(
            text(
                "SELECT * FROM telemetry_events WHERE workspace_id=:w AND event_id=:id "
                "AND type='log' AND occurred_us>=:cut"
            ),
            {"w": str(wid), "id": str(event_id), "cut": int((time() - 7 * 86400) * 1e6)},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(404)
    stamp = row["occurred_us"]
    params = {
        "w": str(wid),
        "env": row["environment_id"],
        "s": row["service_id"],
        "t": row["template"],
        "hi": stamp + 1,
        "lo": stamp + 1 - 60000000,
        "prev": stamp + 1 - 120000000,
        "tr": row["trace_id"],
        "sp": row["span_id"],
    }
    scope = "workspace_id=:w AND environment_id=:env AND service_id=:s"
    counts = db.execute(
        text(
            "SELECT COUNT(*) AS n,COUNT(CASE WHEN occurred_us>=:lo THEN 1 END) "
            "AS current_count FROM telemetry_events WHERE "
            + scope
            + " AND type='log' AND template=:t AND occurred_us>=:prev AND occurred_us<:hi"
        ),
        params,
    ).one()
    span = db.scalar(
        text(
            "SELECT document FROM telemetry_events WHERE "
            + scope
            + " AND type='span' AND trace_id=:tr AND span_id=:sp"
        ),
        params,
    )
    metrics = {
        r.metric: r.mean
        for r in db.execute(
            text(
                "SELECT metric,AVG(value) AS mean FROM telemetry_events WHERE "
                + scope
                + " AND type='metric' AND occurred_us>=:lo AND occurred_us<:hi GROUP BY metric"
            ),
            params,
        )
    }
    return LogContext(
        template=row["template"],
        current_count=counts.current_count,
        previous_count=counts.n - counts.current_count,
        window_seconds=60,
        span=Event.model_validate_json(span) if span else None,
        metrics=metrics,
    )


def page(db: Connection, wid: UUID, filters: LogFilters | ExportFilters, kind: str) -> Page:
    binding = sha256(
        (str(wid) + kind + filters.model_dump_json(exclude={"cursor"})).encode()
    ).hexdigest()[:16]
    end = window_end(db, wid, filters)
    if isinstance(filters, ExportFilters) and filters.until:
        end = int(filters.until.timestamp() * 1e6)
        if not int((time() - 7 * 86400) * 1e6) < end <= int((time() + 301) * 1e6):
            raise HTTPException(422)
    after: tuple[int, str] | None = None
    if filters.cursor:
        try:
            key, end, stamp, eid = json.loads(base64.urlsafe_b64decode(filters.cursor.encode()))
            if (
                key != binding
                or type(end) is not int
                or type(stamp) is not int
                or not 0 < stamp <= end <= int((time() + 301) * 1e6)
            ):
                raise ValueError
            after = (stamp, str(UUID(eid)))
        except (ValueError, TypeError, AttributeError):
            raise HTTPException(422) from None
    scope, params = selection(wid, filters, end)
    if isinstance(filters, ExportFilters):
        if filters.features_only:
            scope += " AND type='metric'"
    if after:
        op = "<" if kind == "log" else ">"
        scope += f" AND (occurred_us,event_id){op}(:stamp,:eid)"
        params.update(stamp=after[0], eid=after[1])
    if isinstance(filters, LogFilters):
        scope += " AND type=:kind"
        params["kind"] = kind
        for column, value in (("severity", filters.severity), ("trace_id", filters.trace_id)):
            if value:
                scope += f" AND {column}=:{column}"
                params[column] = value
        if filters.search:
            scope += " AND LOWER(message) LIKE :search ESCAPE '!'"
            params["search"] = (
                "%"
                + filters.search.lower().replace("!", "!!").replace("%", "!%").replace("_", "!_")
                + "%"
            )
    rows = (
        db.execute(
            text(
                "SELECT occurred_us,event_id,document FROM telemetry_events WHERE "
                + scope
                + (
                    " ORDER BY occurred_us DESC,event_id DESC"
                    if kind == "log"
                    else " ORDER BY occurred_us,event_id"
                )
                + " LIMIT 101"
            ),
            params,
        )
        .mappings()
        .all()
    )
    cursor = None
    if len(rows) > 100:
        last = rows[99]
        cursor = base64.urlsafe_b64encode(
            json.dumps([binding, end, last["occurred_us"], last["event_id"]]).encode()
        ).decode()
    return Page(
        items=[Event.model_validate_json(r["document"]) for r in rows[:100]], next_cursor=cursor
    )
