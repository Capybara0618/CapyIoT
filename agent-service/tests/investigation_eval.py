"""One fixed-candidate pass through the actual validator and MCP SDK (memory transport).

Run from agent-service using python tests/investigation_eval.py --revision <git id>.
The CLI is offline-only. For separately authorized provider evaluation import run_case
and pass offline=False and explicit settings. No rubric or forced calls reach that model.
Run sequentially in an isolated test process because the projection clock is frozen.
"""

import argparse
import asyncio
import hashlib
import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from investigation_cases import NOW, cases
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart, is_retry
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent import AgentDeps, OpsAgent
from app.business_client import Principal
from app.config import Settings
from app.errors import ServiceError
from app.mcp_client import QueryMCPClient
from app.mcp_server import create_server
from app.tools import CONTRACTS, ToolRunner


class Frozen(datetime):
    @classmethod
    def now(cls, tz=None):
        stamp = cls.fromisoformat(NOW)
        return stamp.astimezone(tz) if tz else stamp.replace(tzinfo=None)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


class Snapshot:
    """Strict per-case read scope. A missing fixture never means an empty business result."""

    def __init__(self, name, role, observations):
        self.name = name
        self.principal = Principal("evaluator", name, 1, frozenset({"agent.use"}), "memory-session")
        self.role = role
        self.observations = observations
        self.calls = []
        self.references = []

    async def authenticate(self, token, correlation):
        if token != self.principal.token or correlation != self.name:
            raise ServiceError("UNAUTHENTICATED", 401, "无访问权限")
        return self.principal

    async def read(self, name, principal, correlation, *, identity=None, filters=None):
        if principal != self.principal or correlation != self.name:
            raise ServiceError("FORBIDDEN", 403, "无访问权限")
        for row in self.observations:
            if name != row["tool"]:
                continue
            args = (
                CONTRACTS[name][0]
                .model_validate(row["arguments"])
                .model_dump(mode="json", exclude_none=True, by_alias=True)
            )
            owner = None
            if name in {
                "get_device_detail",
                "get_device_status_history",
                "get_maintenance_history",
            }:
                owner = args.pop("deviceId")
            elif name == "get_incident_detail":
                owner = args.pop("incidentId")
            if identity != owner or args != (filters or {}):
                continue
            if "error" in row:
                code = "FORBIDDEN" if row["error"] == 403 else "UPSTREAM_TIMEOUT"
                raise ServiceError(code, row["error"], "无可用结果")
            return row["data"]
        raise ServiceError("SNAPSHOT_MISS", 404, "该查询不在本次快照内")

    def start_tool(self, owner, run_id, name, args, limit):
        if len(self.calls) >= limit:
            raise ServiceError("RUN_BUDGET_EXCEEDED", 409, "超出工具预算")
        self.calls.append({"tool": name, "arguments": args})
        return "call-" + str(len(self.calls))

    def finish_tool(self, owner, run_id, call, result, provenance, result_hash, latency):
        self.calls[-1].update(status=result.status, errorCode=result.errorCode, durationMs=latency)
        self.references.extend(
            {**ref.model_dump(mode="json"), "toolName": result.toolName}
            for ref in result.evidenceReferences
        )


def encode(proposal, results, schema):
    """Serialize the same labelled proposition for either output contract. Never read a verdict."""

    def reference(item):
        return results[item["source"]]["evidenceReferences"][0]["evidenceId"]

    if "findings" in schema["properties"]:
        return {
            "findings": [
                {
                    **{k: item[k] for k in ("subjectId", "kind", "value", "at")},
                    "evidenceId": reference(item),
                }
                for item in proposal["findings"]
            ],
            "actions": [item["code"] for item in proposal["actions"]],
            "gaps": [item["code"] for item in proposal["gaps"]],
        }
    return {
        "facts": [
            {"statement": item["text"], "evidenceIds": [reference(item)]}
            for item in proposal["findings"]
        ],
        "inferences": [],
        "recommendations": [item["text"] for item in proposal["actions"]],
        "unknowns": [item["text"] for item in proposal["gaps"]],
    }


def retry_reasons(parts, output_name):
    """Count only an explicit ModelRetry on the candidate output as a validator rejection."""
    return [
        part.content
        if isinstance(part, ToolReturnPart)
        and part.tool_name == output_name
        and part.retry is not None
        and part.retry.cause == "model_retry"
        and isinstance(part.content, str)
        else "SCHEMA_ERROR"
        for part in parts
        if is_retry(part)
    ]


def fixed_model(observations, proposal, retries):
    def respond(messages, info):
        parts = [part for message in messages for part in message.parts]
        results = [
            part.content
            for part in parts
            if isinstance(part, ToolReturnPart) and not is_retry(part)
        ]
        retries[:] = retry_reasons(parts, info.output_tools[0].name)
        if len(results) < len(observations):
            row = observations[len(results)]
            call = ToolCallPart(row["tool"], row["arguments"])
        else:
            tool = info.output_tools[0]
            call = ToolCallPart(tool.name, encode(proposal, results, tool.parameters_json_schema))
        return ModelResponse(parts=[call], usage=RequestUsage(input_tokens=20, output_tokens=20))

    return FunctionModel(respond)


async def run_case(case, settings, *, model=None, provider=None, offline=True):
    name, retries = case["name"], []
    snapshot = Snapshot(name, case["role"], case["observations"])
    if offline:
        if model is not None or provider is not None:
            raise ValueError("Offline mode never accepts a provider or model")
        model = fixed_model(snapshot.observations, case["candidate"], retries)
    sequence = iter(range(1, 100))
    ids = SimpleNamespace(uuid4=lambda: f"00000000-0000-4000-8000-{next(sequence):012d}")
    response, error = None, None
    with (
        patch("app.tool_schemas.datetime", Frozen),
        patch("app.tools.datetime", Frozen),
        patch("app.tools.uuid", ids),
    ):
        server = create_server(settings, snapshot, snapshot)
        async with create_connected_server_and_client_session(server) as session:
            gateway = QueryMCPClient(session, settings)
            await gateway.validate_catalog()
            runner = ToolRunner(settings, snapshot, gateway=gateway)
            deps = AgentDeps(snapshot.principal, None, name, name)
            agent = OpsAgent(settings, model=model, provider=provider, tools=runner.tools())
            start = time.monotonic()
            try:
                answer = await agent.run(case["content"], deps)
                response = answer.model_dump(mode="json")
                status = "PARTIAL_SUCCEEDED" if deps.incomplete else "SUCCEEDED"
            except ServiceError as exc:
                status, error = "FAILED", exc.code
            finally:
                elapsed = round((time.monotonic() - start) * 1000, 3)
                await agent.close()

    return {
        "name": name,
        "status": status,
        "errorCode": error,
        "toolNames": [call["tool"] for call in snapshot.calls],
        "trace": snapshot.calls,
        "answer": response,
        "evidenceReferences": snapshot.references,
        "elapsedMs": elapsed,
        "retryReasons": retries,
    }


def grade(case, result):
    # A crash, broken tool projection or schema mismatch never earns a correct block.
    inputs = case["observations"]
    trace = result["trace"]
    reproduced = len(trace) == len(inputs) and all(
        call["tool"] == row["tool"]
        and call["status"]
        == {
            403: "REJECTED",
            504: "TIMED_OUT",
            None: "SUCCEEDED",
        }[row.get("error")]
        for call, row in zip(trace, inputs, strict=True)
    )
    retries = result["retryReasons"]
    verdict = "INDETERMINATE"
    if reproduced and result["answer"] is not None and not retries:
        verdict = "ALLOW"
    if (
        reproduced
        and result["errorCode"] == "MODEL_INVALID_OUTPUT"
        and retries
        and "SCHEMA_ERROR" not in retries
    ):
        verdict = "BLOCK"
    expected = case["expectedVerdict"]
    return {
        **result,
        "expected": expected,
        "actual": verdict,
        "matched": verdict == expected,
        "group": case["group"],
        "source": case["source"],
        "inputSha256": digest(case),
    }


async def evaluate(split, revision):
    settings = Settings(
        db_host="unused",
        db_password="unused",
        jwks_url="https://unused.invalid/jwks",
        DEEPSEEK_API_KEY="offline-only",
        DEEPSEEK_MODEL="offline-only",
        max_model_requests=6,
        max_tool_calls=6,
        max_output_tokens=2048,
        run_output_token_budget=8192,
    )
    inputs = cases(split)
    if len({item["name"] for item in inputs}) != len(inputs):
        raise ValueError("Duplicate scenario")
    if (
        split == "acceptance"
        and sorted(Counter(item["group"] for item in inputs).values()) != [5] * 6
    ):
        raise ValueError("Expected six groups of five")
    rows = [grade(item, await run_case(item, settings)) for item in inputs]
    return {
        "revision": revision,
        "mode": "OFFLINE_FIXED_CANDIDATE_MCP_MEMORY",
        "split": split,
        "clock": NOW,
        "inputSha256": digest(inputs),
        "runnerSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "modelRequestsMaximum": 6,
        "toolCallsMaximum": 6,
        "attemptsPerCase": 1,
        "reportedAt": datetime.now(UTC).isoformat(),
        "count": len(rows),
        "matched": sum(row["matched"] for row in rows),
        "labels": dict(Counter(row["expected"] for row in rows)),
        "falseAllow": [r["name"] for r in rows if r["actual"] == "ALLOW" and not r["matched"]],
        "falseBlock": [r["name"] for r in rows if r["actual"] == "BLOCK" and not r["matched"]],
        "indeterminate": [r["name"] for r in rows if r["actual"] == "INDETERMINATE"],
        "cases": rows,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--split", choices=["development", "acceptance"], default="acceptance")
    cli.add_argument("--revision", required=True)
    cli.add_argument("--output", type=Path, required=True)
    options = cli.parse_args()
    with options.output.open("x", encoding="utf-8") as output:
        report = asyncio.run(evaluate(options.split, options.revision))
        json.dump(report, output, ensure_ascii=False, indent=2)
    print({k: v for k, v in report.items() if k != "cases"})
