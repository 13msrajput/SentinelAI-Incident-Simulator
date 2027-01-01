"""Executed via stdin in a throwaway API image, after the synthetic issuer fixture."""

import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from statistics import median
from time import perf_counter
from uuid import uuid4

from app.main import app
from fastapi.testclient import TestClient


def profile_pool(engine):
    """Measure only the disposable TestClient worker. Never retain SQL or arguments."""
    from sqlalchemy import event
    from sqlalchemy.exc import TimeoutError

    samples = defaultdict(list)
    acquire = engine.pool.connect

    def timed_acquire():
        start = perf_counter()
        try:
            connection = acquire()
        except TimeoutError:
            samples["pool_timeout"].append(1000 * (perf_counter() - start))
            raise
        samples["pool_acquire"].append(1000 * (perf_counter() - start))
        return connection

    engine.pool.connect = timed_acquire

    @event.listens_for(engine, "checkout")
    def checkout(_, record, proxy):
        record.info["start"] = perf_counter()

    @event.listens_for(engine, "checkin")
    def checkin(_, record):
        start = record.info.pop("start", None)
        if start is not None:
            samples["pool_hold"].append(1000 * (perf_counter() - start))

    @event.listens_for(engine, "before_cursor_execute")
    def before(conn, cursor, statement, params, context, many):
        context.profile_start = perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def after(conn, cursor, statement, params, context, many):
        elapsed = 1000 * (perf_counter() - context.profile_start)
        kind = "other"
        for marker, label in (
            ("sentinel.admit", "admission"),
            ("pg_advisory_xact_lock", "lock_and_scope"),
            ("json_to_recordset", "event_insert"),
        ):
            if marker in statement:
                kind = label
                break
        samples[kind].append(elapsed)

    return samples


def exercise(issuer, origin="https://sentinel-rehearsal.onrender.com"):
    app.state.provider = issuer.provider
    with TestClient(app, base_url=origin) as c:

        def login(**claims):
            return {
                "Authorization": "Bearer " + issuer.session(**claims)["access_token"]
            }

        assert c.get("/api/v1/auth/session", headers=login(exp=1)).status_code == 401
        assert (
            c.get("/api/v1/auth/session", headers=login(confirmed=False)).status_code
            == 403
        )
        auth = login()
        response = c.post(
            "/api/v1/workspaces", headers=auth, json={"name": "Synthetic"}
        )
        wid = response.raise_for_status().json()["id"]
        base = "/api/v1/workspaces/" + wid
        second = login()
        assert c.get(base, headers=second).status_code == 404
        assert c.get(base, headers=auth).status_code == 200
        invite = c.post(
            base + "/members", headers=auth, json={"role": "viewer"}
        ).raise_for_status()

        def claim(_):
            return c.post(
                "/api/v1/invitations/accept",
                headers=second,
                json={"code": invite.json()["code"]},
            ).status_code

        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(claim, range(2))) == [200, 404]
        member = c.get("/api/v1/me", headers=second).json()["id"]
        assert c.delete(base + "/members/" + member, headers=auth).status_code == 204
        assert c.get(base, headers=second).status_code == 404
        print("Expired, unconfirmed, one-use invitation and membership removal passed")

        def generate_batch(size):
            events = [
                {
                    "workspace_id": wid,
                    "environment_id": "application",
                    "event_id": str(uuid4()),
                    "service_id": "sentinel-api",
                    "occurred_at": datetime.now(UTC).isoformat(),
                    "payload": {"type": "log", "message": "Benchmark observation"},
                }
                for _ in range(size)
            ]
            return {"events": events}

        def send(size):
            batch = generate_batch(size)
            start = perf_counter()
            result = c.post(base + "/telemetry/batches", json=batch, headers=auth)
            elapsed = round((perf_counter() - start) * 1000, 2)
            if result.is_success:
                assert result.json()["accepted"] == size
            return result.status_code, elapsed

        timings = (
            profile_pool(app.state.database)
            if __name__ == "__main__" and os.getenv("M12_IMPORT_PROFILE") == "1"
            else None
        )
        failed = 0
        for size in (10, 100):
            for width in (1, 4):
                with ThreadPoolExecutor(width) as pool:
                    results = list(pool.map(send, [size] * 6))
                failed += sum(status != 200 for status, _ in results)
                print(
                    "batches",
                    size,
                    width,
                    results,
                    "median ms",
                    median(t for _, t in results),
                )
                if timings is not None:
                    for name, values in sorted(timings.items()):
                        print(
                            "timing",
                            size,
                            width,
                            name,
                            len(values),
                            round(median(values), 3),
                            round(max(values), 3),
                        )
                    timings.clear()
        # After timing, check that the bulk path preserved the canonical bytes
        # used for deduplication, including quotes and non-ASCII text.
        body = generate_batch(2)
        body["events"][0]["payload"]["message"] = 'Check "quoted" \u03b1'
        url = base + "/telemetry/batches"
        assert (
            c.post(url, json=body, headers=auth).raise_for_status().json()["accepted"]
            == 2
        )
        assert (
            c.post(url, json=body, headers=auth).raise_for_status().json()["duplicates"]
            == 2
        )
        body["events"][0]["payload"]["message"] = "Changed"
        assert c.post(url, json=body, headers=auth).status_code == 409
        assert c.post("/api/v1/auth/logout", headers=auth).status_code == 204
        assert c.get(base, headers=auth).status_code == 401
        assert failed == 0, "One or more import requests failed"


if __name__ == "__main__":
    exercise(Issuer())  # noqa: F821 - supplied by the disposable driver
