"""Validate the disposable Docker topology without starting an engine or using secrets."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify(overlay: bool) -> None:
    command = ["docker", "compose", "--env-file", ".env.example", "-f", "compose.yaml"]
    if overlay:
        command.extend(["-f", "deploy/latency.yaml"])
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
    env.update(M12_ADMIN="check", M12_API="check", M12_MIGRATE="check", M12_CPU="0.1")

    for profile in ("default", "targeted", "migration", "monitoring", "*"):
        args = command.copy()
        if profile not in {"default", "targeted"}:
            args.extend(["--profile", profile])
        args.extend(["config", "--format", "json"])
        if profile == "targeted":
            args.append("monitor")
        result = subprocess.check_output(args, env=env, cwd=ROOT)
        services = json.loads(result)["services"]
        expected = {"api", "pg"}
        if overlay:
            expected.add("latency")
        if profile in {"migration", "*"}:
            expected.add("migrate")
        if profile in {"monitoring", "targeted", "*"}:
            expected.add("monitor")
        if profile != "targeted" and set(services) != expected:
            raise ValueError(f"Unexpected services for {profile}")
        if "monitor" in expected:
            monitor = services["monitor"]
            if (
                monitor.get("network_mode") != "service:api"
                or monitor.get("networks")
                or monitor.get("ports")
                or monitor["command"] != ["probe"]
                or set(monitor["environment"]) != {"API_HOST", "SENTINEL_PROFILE"}
            ):
                raise ValueError("Monitor must only probe the API namespace")
        for name in {"api", "pg", "migrate"}.intersection(services):
            if set(services[name]["networks"]) != {"lab"}:
                raise ValueError(f"Unexpected network for {name}")
        if (
            "latency" in services
            and services["latency"]["network_mode"] != "service:pg"
        ):
            raise ValueError("Delay relay must share the database namespace")
        print("delay" if overlay else "base", profile, "validated")


if __name__ == "__main__":
    verify(False)
    verify(True)
