"""Local extractive synthesis. The provider may select only verified findings."""

import asyncio
import json
from time import perf_counter
from typing import Any, Literal

import httpx
from pydantic import Field, ValidationError, model_validator

from app.config import OLLAMA_LOOPBACK
from app.knowledge.report import Report
from app.telemetry.models import Model, redact

MODEL = "qwen2.5:1.5b"
MODEL_DIGEST = "65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b"
PROMPT_VERSION = "schema-selection-v1"


def selection_context(report: Report) -> tuple[dict[int, str], str]:
    """Present only saved evidence. Local indices resolve within this report."""
    options: dict[int, str] = {}
    passages: dict[int, str] = {}
    for idx, claim in enumerate(report.claims):
        if claim.section in {"Runbook guidance", "Recommended diagnostic steps"}:
            excerpt = report.sources[claim.citation].fields.get("excerpt")
            if isinstance(excerpt, str) and len(passages) < 2:
                passages[idx] = redact(excerpt).encode()[:160].decode(errors="ignore")
                options[idx] = "Retrieved runbook passage"

    def encode() -> str:
        return json.dumps(
            {"findings": options, "untrusted_passages": passages},
            ensure_ascii=False,
            separators=(",", ":"),
        )

    for idx, claim in enumerate(report.claims):
        if claim.section in {
            "Executive summary",
            "Ranked hypotheses",
            "Recovery assessment",
            "Observed symptoms",
        }:
            options[idx] = redact(claim.text)
            if len(encode().encode()) > 1400:
                del options[idx]
    return options, encode()


class Selection(Model):
    findings: list[int] = Field(min_length=1, max_length=3, strict=True)

    @model_validator(mode="after")
    def distinct(self) -> "Selection":
        if len(set(self.findings)) != len(self.findings):
            raise ValueError("Duplicate finding")
        return self


def chat_request(report: Report) -> tuple[dict[int, str], dict[str, Any]]:
    options, items = selection_context(report)
    if not options:
        raise ValueError("No eligible findings")
    schema = Selection.model_json_schema()
    schema["properties"]["findings"]["items"]["enum"] = list(options)
    return options, {
        "model": MODEL,
        "stream": False,
        "keep_alive": "15s",
        "format": schema,
        "options": {
            "temperature": 0,
            "seed": 7,
            "num_ctx": 2048,
            "num_predict": 256,
            "num_thread": 2,
            "num_gpu": 0,
        },
        "messages": [{"role": "user", "content": items}],
    }


async def packet(
    client: httpx.AsyncClient,
    method: Literal["GET", "POST"],
    path: str,
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    async with client.stream(method, OLLAMA_LOOPBACK + path, json=body) as response:
        response.raise_for_status()
        data = bytearray()
        async for part in response.aiter_bytes(4096):
            data.extend(part)
            if len(data) > 65536:
                raise ValueError("Provider response exceeded limit")
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError("Invalid provider response")
        return result


async def explain(report: Report, client: httpx.AsyncClient) -> None:
    started = perf_counter()
    try:
        async with asyncio.timeout(45):
            tags = await packet(client, "GET", "/api/tags")
            digest = next((m.get("digest") for m in tags["models"] if m.get("name") == MODEL), None)
            if digest != MODEL_DIGEST:
                report.provider_status = "Approved local model unavailable"
                return
            options, body = chat_request(report)
            report.prompt_version = PROMPT_VERSION
            result = await packet(client, "POST", "/api/chat", body)
            if (
                result.get("model") != MODEL
                or result.get("done") is not True
                or result.get("done_reason", "stop") != "stop"
                or result["message"].get("tool_calls")
            ):
                raise ValueError("Incomplete inference")
            answer = Selection.model_validate_json(result["message"]["content"], strict=True)
            if any(j not in options for j in answer.findings):
                raise ValueError("Finding outside context")
            report.highlights = answer.findings
            report.model = MODEL
            report.model_digest = digest
            report.mode = "local_llm"
            report.provider_status = "Local model selected cited findings"
            report.usage = {
                k: result[k]
                for k in ("prompt_eval_count", "eval_count")
                if type(result.get(k)) is int and result[k] >= 0
            }
            for key in ("load_duration", "prompt_eval_duration", "eval_duration", "total_duration"):
                value = result.get(key)
                if type(value) is int and value >= 0:
                    report.duration_ms[key] = round(value / 1_000_000, 3)
    except (TimeoutError, httpx.TimeoutException):
        report.provider_status = "Local provider timed out"
    except httpx.HTTPError:
        report.provider_status = "Local provider unavailable"
    except (ValueError, ValidationError, KeyError, TypeError, AttributeError):
        report.provider_status = "Local provider output failed validation"
    finally:
        report.duration_ms["provider"] = round((perf_counter() - started) * 1000, 3)
