"""Collect an incident's scoped evidence into a citeable historical report."""

import json
from time import perf_counter
from typing import Literal, Self
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, JsonValue, model_validator
from sqlalchemy import text

from app.identity.access import Access
from app.incidents.models import Incident, Snapshot
from app.incidents.store import EVENT, params, saved
from app.knowledge.library import Search, edition, search
from app.knowledge.retrieval import Hit, chunks
from app.telemetry.models import Event, Log, Metric, Model, Span, redact


class Source(Model):
    title: str
    fields: dict[str, JsonValue]


class Claim(Model):
    section: str
    text: str
    citation: str


class Report(Model):
    workspace: UUID
    environment: str
    incident: str
    revision: int
    snapshot: int | None
    mode: Literal["deterministic", "local_llm"] = "deterministic"
    generator: str = "incident-reader-v1"
    retrieval: str = "tfidf-v1"
    model: str | None = None
    model_digest: str | None = None
    prompt_version: str | None = None
    provider_status: str = "Offline generator selected"
    duration_ms: dict[str, float] = Field(default_factory=dict)
    usage: dict[str, int] = Field(default_factory=dict)
    sources: dict[str, Source] = Field(default_factory=dict)
    claims: list[Claim] = Field(default_factory=list)
    highlights: list[int] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)

    def matches(
        self,
        workspace: object,
        environment: object,
        incident: object,
        revision: int,
        snapshot: int | None,
    ) -> bool:
        """Bind the serialized evidence back to its authorized ledger row."""
        return (
            str(self.workspace) == workspace
            and self.environment == environment
            and self.incident == incident
            and self.revision == revision
            and self.snapshot == snapshot
            and bool(self.claims)
            and self.claims[0].citation == f"incident/{incident}/{revision}"
        )

    @model_validator(mode="after")
    def validate_sources(self) -> Self:
        if any(x.citation not in self.sources for x in self.claims):
            raise ValueError("Unresolved citation")
        if any(i < 0 or i >= len(self.claims) for i in self.highlights):
            raise ValueError("Unknown finding")
        return self

    def cite(self, section: str, statement: str, ref: str, title: str, /, **fields: object) -> None:
        if ref not in self.sources:
            self.sources[ref] = Source.model_validate({"title": title, "fields": fields})
        self.claims.append(Claim(section=section, text=statement, citation=ref))


def inspect_snapshot(r: Report, snap: Snapshot, rev: int) -> None:
    ref = f"snapshot/{rev}"
    r.cite(
        "Recovery assessment",
        f"Recovery was {snap.recovery} at capture.",
        ref,
        f"Evidence snapshot · r{rev}",
        start_us=snap.start_us,
        end_us=snap.end_us,
        recovery=snap.recovery,
        detector=snap.model_version,
        ranking=snap.algorithm,
        topology=snap.topology_revision,
        health=snap.health,
        recovery_samples=[s.model_dump(mode="json") for s in snap.healthy_samples[:24]],
    )
    if not snap.group or not snap.group.candidates:
        r.gaps.append("The selected snapshot contains no ranked origin.")
        return
    for pos, c in enumerate(snap.group.candidates[:3], 1):
        key = f"{ref}/candidates/{pos}"
        s = c.signal
        r.cite(
            "Ranked hypotheses",
            f"{pos}. {c.service} · ordinal rank score {c.score:g} ({snap.group.state}).",
            key,
            f"{c.service} · stored candidate",
            service=c.service,
            score=c.score,
            position=pos,
            state=snap.group.state,
            algorithm=snap.algorithm,
            first_tick=c.first,
            conflicting_dependencies=c.conflict,
        )
        r.cite(
            "Observed symptoms",
            f"{c.service} recorded {s.latency_ms:g} ms mean latency and "
            f"{s.error_pct:g}% request errors.",
            f"{ref}/signal/{s.event_id}",
            f"{c.service} · anomaly observation",
            **s.model_dump(mode="json"),
        )
        if c.paths:
            r.cite(
                "Dependency and potential impact",
                f"{c.service} has paths to {', '.join(sorted(c.paths))} in the affected group.",
                f"{key}/paths",
                "Captured dependency paths",
                paths=c.paths,
                topology=snap.topology_revision,
            )
        r.gaps.extend(f"{c.service} · {x}" for x in c.missing)
        if c.conflict:
            r.gaps.append(f"{c.service} also calls failing dependencies: {', '.join(c.conflict)}.")
    r.gaps.append(
        "Ranking uses simulator signals and graph relationships. The scores have no "
        "probability calibration."
    )


def collect_events(access: Access, r: Report, i: Incident, snap: Snapshot) -> list[str]:
    if not snap.group or not i.run_id:
        return []
    query_terms = []
    for c in snap.group.candidates[:2]:
        signal = c.signal
        rows = access.db.execute(
            text(
                "SELECT document FROM telemetry_events WHERE workspace_id=:w AND "
                "environment_id=:env AND run_id=:run AND service_id=:service AND "
                "occurred_us>=:lo AND occurred_us<=:hi AND (event_id IN (:metric,"
                ":log) OR (type='span' AND trace_id=:trace AND span_id=:span)) "
                "ORDER BY type,event_id LIMIT 3"
            ),
            dict(
                w=str(r.workspace),
                env=r.environment,
                run=i.run_id,
                service=c.service,
                lo=snap.start_us,
                hi=snap.end_us,
                metric=signal.event_id,
                log=signal.log_id,
                trace=signal.trace,
                span=snap.span_ids.get(c.service),
            ),
        ).scalars()
        types = set()
        for raw in rows:
            event = Event.model_validate_json(raw)
            payload = event.payload
            if isinstance(payload, Metric):
                summary = f"{c.service} · {payload.name} {payload.value:g} {payload.unit}"
            elif isinstance(payload, Log):
                summary = f"{c.service} log · {redact(payload.message)}"
                if c == snap.group.candidates[0]:
                    query_terms.append(redact(payload.message))
            elif isinstance(payload, Span):
                summary = f"{c.service} span · {payload.duration_ms:g} ms · {payload.status}"
            else:
                continue
            types.add(payload.type)
            r.cite(
                "Supporting telemetry",
                summary,
                "event/" + str(event.event_id),
                payload.type.title() + " record",
                service=c.service,
                occurred_at=event.occurred_at.isoformat(),
                trace_id=event.trace_id,
                span_id=event.span_id,
                payload=payload.model_dump(mode="json"),
            )
        if missing := {"metric", "log", "span"} - types:
            r.gaps.append(
                f"{c.service} · linked {', '.join(sorted(missing))} records "
                "unavailable in this window."
            )
    return query_terms


def assemble(access: Access, wid: UUID, i: Incident, selected: int | None) -> Report:
    start = perf_counter()
    pair = saved(access, wid, i, selected)
    if selected is not None and not pair:
        raise HTTPException(422)
    r = Report(
        workspace=wid,
        environment=i.environment_id,
        incident=i.id,
        revision=i.revision,
        snapshot=pair[0] if pair else None,
    )
    r.cite(
        "Executive summary",
        f"{i.reference} was recorded as {i.severity} and {i.status} at revision {i.revision}.",
        f"incident/{i.id}/{i.revision}",
        "Incident projection at investigation start",
        reference=i.reference,
        status=i.status,
        severity=i.severity,
        services=i.services,
        revision=i.revision,
        title=redact(i.title),
    )
    terms = [redact(i.title), redact(i.description)]
    service = i.services[0] if i.services else None
    if pair:
        rev, snap = pair
        inspect_snapshot(r, snap, rev)
        terms = collect_events(access, r, i, snap) + terms
        if snap.group and snap.group.candidates:
            service = snap.group.candidates[0].service
    else:
        r.gaps.append(
            "No correlated snapshot is attached. Metrics, logs, traces, recovery "
            "and a ranked cause cannot be established from this record."
        )
    for row in access.db.execute(
        text(
            "SELECT revision,kind,payload FROM incident_events WHERE "
            + EVENT
            + (
                " AND kind IN ('assessment','note','postmortem','response',"
                "'resolution') AND revision<=:rev ORDER BY revision DESC LIMIT 8"
            )
        ),
        {**params(wid, i.environment_id, i.id), "rev": i.revision},
    ):
        d = json.loads(row.payload)
        fields = {
            k: redact(v) if isinstance(v, str) else v
            for k, v in d.items()
            if k
            in {
                "snapshot",
                "decision",
                "reason",
                "service",
                "summary",
                "outcome",
                "destination",
                "manual_verification_revision",
            }
            and isinstance(v, (str, int))
        }
        if row.kind == "assessment":
            if fields.get("snapshot") != r.snapshot:
                continue
            if fields.get("decision") in {"rejected", "alternative", "unknown"}:
                r.gaps.append(
                    f"Operator assessment at r{row.revision} leaves the ranked cause "
                    "disputed or unresolved."
                )
        r.cite(
            "Operator history",
            f"r{row.revision} · {row.kind} · "
            + str(
                fields.get("decision")
                or fields.get("summary")
                or fields.get("reason")
                or fields.get("outcome")
                or "recorded"
            ),
            f"history/{row.revision}",
            f"Incident revision {row.revision}",
            kind=row.kind,
            **fields,
        )
    collected = perf_counter()
    hits = search(access.db, wid, Search(query=" ".join(terms)[:160], service=service))
    retrieved = perf_counter()
    for h in hits:
        r.cite(
            "Runbook guidance",
            f"{h.title} · {h.section}",
            h.citation,
            f"{h.title} · v{h.version}",
            document=h.doc_id,
            version=h.version,
            section=h.section,
            start=h.start,
            end=h.end,
            excerpt=h.excerpt,
            score=h.score,
        )
    if not hits:
        r.gaps.append("No matching operational passage was found for the selected service.")
    else:
        first = hits[0]
        book = edition(access.db, wid, UUID(first.doc_id), first.version)
        diagnostic = next(
            (
                p
                for p in chunks(book.document.body)
                if p.section.lower() in {"diagnostic steps", "troubleshooting steps"}
            ),
            None,
        )
        if diagnostic:
            passage = Hit(
                **diagnostic.model_dump(),
                doc_id=book.id,
                version=book.version,
                title=book.document.title,
                service=book.document.service,
            )
            r.cite(
                "Recommended diagnostic steps",
                "Review the cited procedure and compare it with the historical observations.",
                passage.citation,
                book.document.title,
                document=book.id,
                version=book.version,
                section=passage.section,
                start=passage.start,
                end=passage.end,
                excerpt=passage.excerpt,
            )
    r.gaps.append(
        "Evidence describes a historical incident. Inspect fresh observations "
        "before any operational decision."
    )
    r.highlights = [0] + next(
        ([j] for j, c in enumerate(r.claims) if c.section == "Ranked hypotheses"), []
    )
    r.duration_ms = {
        "context": round((collected - start) * 1000, 3),
        "retrieval": round((retrieved - collected) * 1000, 3),
        "assembly": round((perf_counter() - retrieved) * 1000, 3),
    }
    return Report.model_validate_json(r.model_dump_json())
