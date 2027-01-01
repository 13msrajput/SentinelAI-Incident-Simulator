"""Run against a fresh Compose project only. No external database or browser credentials."""

import argparse
import os
import secrets
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
HOST = "sentinel-rehearsal.onrender.com"
ORIGIN = "https://sentinel-rehearsal.vercel.app"


class Lab:
    def __init__(self):
        self.project = "sentinel-m12-" + secrets.token_hex(6)
        self.roles = {kind: secrets.token_hex(24) for kind in ("api", "migrate")}
        self.env = dict(os.environ, M12_ADMIN=secrets.token_hex(24))
        for kind, key in self.roles.items():
            self.env["M12_" + kind.upper()] = (
                f"postgresql+psycopg://sentinel_{kind}:{key}@pg:5432/rehearsal"
            )

    def compose(self, *args, data=None):
        result = subprocess.run(
            [
                "docker",
                "compose",
                "--env-file",
                os.devnull,
                "-f",
                "compose.yaml",
                *(["-f", "deploy/latency.yaml"] if self.delay else []),
                "--project-name",
                self.project,
                *args,
            ],
            input=data,
            env=self.env,
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode:
            # Do not emit subprocess output containing connection details.
            import re

            for cause in re.findall(
                r'"cause":"(pool_wait|lock_wait|database|query_cancelled|connection)"',
                result.stderr,
            ):
                print("Storage refusal", cause, flush=True)

            for line in result.stdout.splitlines():
                if re.fullmatch(
                    r"batches [0-9 ().,\[\]]+median ms [0-9.]+", line
                ) or re.fullmatch(
                    r"timing [0-9]+ [0-9]+ [a-z_]+ [0-9]+ [0-9.]+ [0-9.]+", line
                ):
                    print(line, flush=True)
            safe = re.findall(r"(?:ERROR|FATAL):\s+([a-zA-Z ]+)", result.stderr)
            if args[0] in ("up", "config"):
                for line in result.stderr.splitlines()[-3:]:
                    if (
                        not any(
                            v in line
                            for v in [*self.roles.values(), self.env["M12_ADMIN"]]
                        )
                        and "://" not in line
                    ):
                        print(line[:240])
            print(
                args[0],
                result.returncode,
                safe[:2],
                re.findall(
                    r"File .[^,]*?, line [0-9]+|[a-zA-Z]+Error:|[a-zA-Z]+Exception:",
                    result.stderr,
                )[-4:],
                flush=True,
            )
            raise RuntimeError("Compose operation failed")
        return result.stdout.strip()

    def sql(self, query):
        return self.compose(
            "exec",
            "-T",
            "pg",
            "psql",
            "-XqAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "postgres",
            "-d",
            "rehearsal",
            data=query,
        )

    def ready(self):
        start = time.perf_counter()
        status = {}
        while time.perf_counter() - start < 110:
            try:
                code = self.client.get("/ready").status_code
                status[code] = status.get(code, 0) + 1
                if code == 200:
                    return round(time.perf_counter() - start, 3)
            except httpx.TransportError:
                pass
            time.sleep(0.5)
        print("Readiness statuses", status, flush=True)
        raise RuntimeError("Readiness failed")

    def start(self):
        self.env["M12_CPU"] = "1" if self.mode == "smoke" else "0.1"
        self.compose("config", "--quiet")
        self.compose("up", "-d", "--wait", "--pull", "never", "pg")
        if self.delay:
            self.compose("up", "-d", "--wait", "--pull", "never", "latency")
            self.sql("CREATE EXTENSION pg_stat_statements")
            print("PostgreSQL relay 2.5 ms each direction", flush=True)
        print("PostgreSQL", self.sql("SHOW server_version"), flush=True)
        self.sql(
            (ROOT / "deploy/bootstrap.sql").read_text()
            + "\n"
            + "\n".join(
                f"ALTER ROLE sentinel_{kind} PASSWORD '{key}';"
                for kind, key in self.roles.items()
            )
        )
        self.compose("run", "--rm", "-T", "migrate")
        if self.mode == "smoke":
            self.compose("run", "--rm", "-T", "migrate")
            assert (
                self.sql("""
                SELECT count(*) FROM pg_class WHERE relnamespace='sentinel'::regnamespace
                AND relkind='r' AND relrowsecurity;
            """)
                == "20"
            )
            print("Repeated migration and RLS inventory passed", flush=True)
        print(
            "Alembic",
            self.sql("SELECT version_num FROM sentinel.alembic_version"),
            flush=True,
        )
        if self.mode == "imports":
            # The signed-issuer control starts its own in-process copy of the image.
            return
        self.compose("up", "-d", "--pull", "never", "api")
        self.connect()
        print("First readiness after compose up (s)", self.ready(), flush=True)
        self.compose("run", "--rm", "-T", "monitor")

    def sample_ready(self):
        from container_load import summarize

        samples = []
        for _ in range(60):
            start = time.perf_counter()
            self.client.get("/ready").raise_for_status()
            samples.append((time.perf_counter() - start) * 1000)
        print("Readiness", summarize(samples), flush=True)
        if self.delay:
            self.sql("SELECT pg_stat_statements_reset()")

    def profile(self):
        import re

        events = self.compose("logs", "--no-color", "api")
        causes = re.findall(
            r'"cause":"(pool_wait|lock_wait|database|query_cancelled|connection)"',
            events,
        )
        statuses = re.findall(r'"status": (\d{3})', events)
        print(
            "Worker status counts",
            {code: statuses.count(code) for code in sorted(set(statuses))},
            "storage refusals",
            causes,
            flush=True,
        )
        print(
            "CPU counters",
            self.compose("exec", "-T", "api", "cat", "/sys/fs/cgroup/cpu.stat"),
            flush=True,
        )
        print(
            "Worker",
            self.compose(
                "exec",
                "-T",
                "api",
                "grep",
                "-E",
                "VmHWM|Threads|ctxt_switches",
                "/proc/1/status",
            ),
            flush=True,
        )
        if self.delay:
            print(
                "SQL calls, total execution ms, max statement ms, query classes",
                self.sql("""
                SELECT sum(calls),round(sum(total_exec_time)::numeric,2),round(max(max_exec_time)::numeric,2),count(*)
                FROM pg_stat_statements WHERE userid='sentinel_api'::regrole
            """),
                flush=True,
            )
            print(
                "Hot query counts",
                self.sql("""
                SELECT split_part(trim(query),' ',1),calls,round(total_exec_time::numeric,2)
                FROM pg_stat_statements WHERE userid='sentinel_api'::regrole
                ORDER BY calls DESC LIMIT 10
            """),
                flush=True,
            )

    def resources(self, workspace: UUID):
        print(
            "Persisted step and state",
            self.sql(
                "SELECT step,state FROM sentinel.simulation_runs WHERE workspace_id='"
                + str(workspace)
                + "'"
            ),
            flush=True,
        )
        print(
            "Events in soak",
            self.sql(
                "SELECT count(*) FROM sentinel.telemetry_events WHERE "
                "workspace_id='" + str(workspace) + "'"
            ),
            flush=True,
        )
        print(
            "Peak RSS",
            self.compose("exec", "-T", "api", "grep", "VmHWM", "/proc/1/status"),
            flush=True,
        )
        print(
            "Database bytes",
            self.sql("SELECT pg_database_size(current_database())"),
            flush=True,
        )
        print(
            "CPU",
            self.compose("exec", "-T", "api", "cat", "/sys/fs/cgroup/cpu.stat"),
            flush=True,
        )

    def connect(self):
        port = self.compose("port", "api", "10000")
        assert port.startswith("127.0.0.1:")
        self.client = httpx.Client(
            base_url="http://" + port + "/api/v1",
            headers={"Host": HOST, "Origin": ORIGIN},
            trust_env=False,
            timeout=5,
            limits=httpx.Limits(keepalive_expiry=2),
        )

    def check(self):
        c = self.client
        assert (
            c.get("/health", headers={"Host": "unexpected.invalid"}).status_code == 400
        )
        assert (
            c.post(
                "/demo-sessions", headers={"Origin": "https://evil.invalid"}
            ).status_code
            == 403
        )
        first, second = [
            c.post("/demo-sessions").raise_for_status().json() for _ in range(2)
        ]
        assert first["workspace_id"] != second["workspace_id"]
        auth = {"Authorization": "Bearer " + first["token"]}
        other = {"Authorization": "Bearer " + second["token"]}
        base = "/workspaces/" + first["workspace_id"]
        path = base + "/simulation-runs"
        result = c.options(
            base + "/overview?minutes=1",
            headers={
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert (
            result.status_code == 200
            and result.headers["access-control-allow-origin"] == ORIGIN
        )
        assert c.get(base, headers=other).status_code == 404
        assert c.post(path, json={}, headers=other).status_code == 404
        assert (
            c.get(
                "/auth/session", headers={"Authorization": "Bearer demo_invalid"}
            ).status_code
            == 401
        )
        assert (
            c.get(
                base + "/telemetry/catalog?environment_id=application", headers=auth
            ).status_code
            == 403
        )
        run = c.post(path, json={"seed": 42}, headers=auth).raise_for_status().json()
        assert c.get(base + "/overview", headers=auth).is_success
        assert c.get(base + "/models", headers=auth).json()["active"] == "outlook-1"
        rid = run["id"]

        def race(_):
            return c.post(
                path + "/" + rid,
                headers=auth,
                json={
                    "action": "fault",
                    "scenario": "database_pool_exhaustion",
                    "version": run["version"],
                },
            ).status_code

        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(race, range(2))) == [200, 412]
        assert self.sql("SELECT count(*) FROM sentinel.simulation_faults") == "1"
        if self.mode == "smoke":
            self.simulator(base, path + "/" + rid, auth, other)
        assert self.sql("SELECT count(*) FROM sentinel.telemetry_events") != "0"
        assert (
            self.sql(
                "SET ROLE sentinel_api; SELECT count(*) FROM sentinel.telemetry_events"
            )
            == "0"
        )
        assert (
            self.sql("""
            SET ROLE sentinel_api;
            SELECT has_table_privilege('sentinel.alembic_version','UPDATE')
                OR has_table_privilege('sentinel.security_events','UPDATE')
                OR has_table_privilege('sentinel.remediation_events','DELETE')
                OR has_table_privilege('sentinel.admission_windows','UPDATE')
                OR has_schema_privilege('sentinel','CREATE');
        """)
            == "f"
        )
        assert (
            self.sql("SELECT rolconnlimit FROM pg_roles WHERE rolname='sentinel_api'")
            == "2"
        )
        print(
            "Trusted browser, two tenants, pooled role, RLS, conflict and capacity passed",
            flush=True,
        )
        start = time.perf_counter()
        self.compose("restart", "--no-deps", "api")
        # Docker may allocate a new loopback port when the worker restarts.
        c.close()
        self.connect()
        c = self.client
        self.ready()
        print(
            "Restart through readiness (s)",
            round(time.perf_counter() - start, 3),
            flush=True,
        )
        assert (
            c.get(base + "/telemetry/catalog", headers=auth).json()["run"]["id"] == rid
        )
        assert c.get(base, headers=other).status_code == 404
        assert (
            self.sql("SELECT used FROM sentinel.admission_windows WHERE bucket='guest'")
            == "2"
        )
        self.restore()
        if self.mode == "load":
            from container_load import measure

            measure(self)
        self.sql("UPDATE sentinel.workspaces SET expires_at=1 WHERE kind='demo'")
        assert c.get(base, headers=auth).status_code == 401
        assert c.post("/demo-sessions").status_code == 201
        assert (
            self.sql(
                "SELECT count(*) FROM sentinel.telemetry_events WHERE environment_id='commerce'"
            )
            == "0"
        )
        print("Expiry and cascade cleanup passed", flush=True)
        if self.mode == "smoke":
            # Simulate a full shared bucket without consuming real admissions.
            self.sql("""
                UPDATE sentinel.admission_windows SET used=5, started=clock_timestamp()
                WHERE bucket='guest'
            """)
            limited = c.post("/demo-sessions")
            assert limited.status_code == 429
            assert 1 <= int(limited.headers["Retry-After"]) <= 60
            assert (
                self.sql("SELECT count(*) FROM sentinel.workspaces WHERE kind='demo'")
                == "1"
            )
            print("Shared quota denial and Retry-After passed", flush=True)

    def simulator(self, base, run, auth, other):
        # Only the two disposable demo principals and the simulated commerce fault.
        c = self.client
        cases = base + "/environments/commerce/incidents"
        case = c.get(cases, headers=auth).raise_for_status().json()["items"][0]
        proposals = cases + "/" + case["id"] + "/remediations"
        assert c.get(proposals, headers=other).status_code == 404
        preview = c.get(proposals, headers=auth).raise_for_status().json()
        assert preview["policy"]["can_request"]
        request = {
            "request_key": str(uuid4()),
            "digest": preview["digest"],
            "action": "commerce.restore",
        }
        proposed = (
            c.post(proposals, headers=auth, json=request).raise_for_status().json()
        )
        decision = proposals + "/" + proposed["id"]

        def command(state, operation):
            return {
                "request_key": str(uuid4()),
                "digest": state["digest"],
                "revision": state["revision"],
                "operation": operation,
                "reason": "Synthetic rehearsal of reviewed simulator evidence",
            }

        def submit(body):
            return c.post(decision, headers=auth, json=body)

        assert submit(command(proposed, "release")).status_code == 409
        approved = submit(command(proposed, "approve")).raise_for_status().json()
        release = command(approved, "release")
        assert c.post(decision, headers=other, json=release).status_code == 404
        verifying = submit(release).raise_for_status().json()
        assert verifying["state"] == "verifying"
        assert submit(release).raise_for_status().json() == verifying
        assert submit(command(verifying, "verify")).status_code == 409
        for version in (3, 4):
            time.sleep(5)
            response = c.post(
                run, headers=auth, json={"action": "tick", "version": version}
            )
            assert response.raise_for_status().json()["version"] == version + 1
        result = submit(command(verifying, "verify")).raise_for_status().json()
        assert result["state"] == "succeeded"
        assert self.sql("SELECT count(*) FROM sentinel.remediation_events") == "6"
        assert self.sql("SELECT status FROM sentinel.incidents LIMIT 1") == "detected"
        print(
            "Synthetic approval, one simulator effect, replay and verified recovery passed",
            flush=True,
        )

    def browser(self, directory: Path) -> None:
        subprocess.run(
            [
                "node",
                "frontend/scripts/rehearse.mjs",
                str(directory.resolve()),
                str(self.client.base_url.port),
            ],
            cwd=ROOT,
            check=True,
        )

    def private(self):
        # No elevated access or verifier switch in the HTTP service. Stop it before using
        # the same image and two-slot role for the disposable signed-issuer process.
        if self.mode != "imports":
            self.compose("stop", "api")
        fixture = (ROOT / "backend/tests/issuer_fixture.py").read_text()
        driver = (ROOT / "scripts/container_private.py").read_text()
        print(
            self.compose(
                "run",
                "--rm",
                "-T",
                *(["-e", "M12_IMPORT_PROFILE=1"] if self.import_profile else []),
                "--entrypoint",
                "python",
                "api",
                "-",
                data=fixture + "\n" + driver,
            ),
            flush=True,
        )

    def restore(self):
        start = time.perf_counter()
        # Entirely inside this ephemeral PostgreSQL service. Never use local application files.
        self.compose(
            "exec",
            "-T",
            "pg",
            "sh",
            "-ec",
            "pg_dump -U postgres -Fc -n sentinel rehearsal -f /tmp/fixture.dump && "
            "createdb -U postgres recovery && "
            "pg_restore -U postgres -e -d recovery /tmp/fixture.dump",
        )
        queries = """
            SELECT version_num FROM sentinel.alembic_version;
            SELECT count(*) FROM sentinel.telemetry_events;
            SELECT count(*) FROM sentinel.security_events;
            SET ROLE sentinel_api;
            SELECT count(*) FROM sentinel.telemetry_events;
        """
        assert self.sql(queries) == self.compose(
            "exec",
            "-T",
            "pg",
            "psql",
            "-XqAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "postgres",
            "-d",
            "recovery",
            data=queries,
        )
        print(
            "Logical restore and role checks (s)",
            round(time.perf_counter() - start, 3),
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=[
            "smoke",
            "load",
            "imports",
            "browser",
            "reads",
            "paired",
            "fixed",
            "soak",
        ],
        default="smoke",
    )
    parser.add_argument("--web", type=Path)
    parser.add_argument("--profile-imports", action="store_true")
    parser.add_argument(
        "--delay", action="store_true", help="Insert a 5 ms minimum database round trip"
    )
    lab = Lab()
    args = parser.parse_args()
    lab.mode = args.mode
    lab.delay = args.delay
    lab.import_profile = args.profile_imports
    if lab.import_profile and lab.mode != "imports":
        parser.error("--profile-imports requires --mode imports")
    if lab.mode == "browser" and not args.web:
        parser.error("Supply the synthetic release directory with --web")
    try:
        lab.start()
        if lab.mode == "browser":
            lab.browser(args.web)
        elif lab.mode in {"reads", "paired", "fixed", "soak"}:
            from container_load import measure

            lab.sample_ready()
            try:
                measure(lab)
            finally:
                lab.profile()
        elif lab.mode == "imports":
            lab.private()
        else:
            lab.check()
            lab.private()
    except Exception:
        import re

        events = lab.compose("logs", "--no-color", "--tail", "30", "api")
        print(
            "Worker",
            re.findall(
                r"Application startup complete|Started server process|[a-zA-Z]+Error:|[a-zA-Z]+Exception:|status.[: ]+[0-9]{3}",
                events,
            )[-15:],
        )
        raise
    finally:
        if hasattr(lab, "client"):
            lab.client.close()
        lab.compose("down", "--timeout", "25")
