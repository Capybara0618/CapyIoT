"""Explicit opt-in first-answer evaluation using a synthetic read-only MCP park.

Run the same shift_*.py files in each revision. Group by dialogue when
reporting results. Selection coverage alone is not a human task-quality grade.
"""

import argparse
import asyncio
import hashlib
import json
import logging
import sys
import time
from collections import defaultdict
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from mcp.shared.memory import create_connected_server_and_client_session
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from duty_cases import TASKS
from investigation_eval import Frozen, Snapshot
from shift_handover import DIALOGUES as HANDOVERS
from shift_park import CLOCK, Park
from shift_questions import DIALOGUES

from app.agent import AgentDeps, OpsAgent
from app.config import Settings
from app.errors import ServiceError
from app.investigation import GAPS
from app.mcp_client import QueryMCPClient
from app.mcp_server import create_server
from app.runtime import QueryRuntime
from app.tools import ToolRunner


class Store(Snapshot):
    """Exercise production context construction and evidence rechecks, without a live DB."""

    def __init__(self, key):
        super().__init__(key, "OPS_SUPERVISOR", [])
        self.site = Park()
        self.messages = []
        self.answers = {}
        self.sources = defaultdict(list)

    async def read(self, name, principal, correlation, *, identity=None, filters=None):
        if principal != self.principal or correlation != self.name:
            raise ServiceError("FORBIDDEN", 403, "No access")
        return self.site.query(name, identity, filters)

    def recent_messages(self, owner, conversation, limit):
        return self.messages[-limit:]

    def run_view(self, owner, run):
        return {"answer": self.answers[run]}

    def finish_tool(self, owner, run, call, result, provenance, result_hash, latency):
        entry = self.calls[int(call.split("-")[-1]) - 1]
        entry.update(status=result.status, errorCode=result.errorCode)
        for ref in result.evidenceReferences:
            self.sources[run].append(
                {
                    **ref.model_dump(mode="json"),
                    "toolName": result.toolName,
                    "authorizationVersion": provenance["authorizationVersion"],
                    "arguments": provenance["arguments"],
                    "resultHash": result_hash,
                }
            )

    def evidence(self, owner, run):
        return self.sources[run]

    def remember(self, run, question, answer, selection):
        self.answers[run] = answer
        for ref in self.sources[run]:
            ref["selection"] = [s for s in selection if s["evidenceId"] == ref["evidenceId"]]
        self.messages.append({"runId": run, "role": "USER", "content": question})
        if answer:
            self.messages.append(
                {
                    "runId": run,
                    "role": "ASSISTANT",
                    "content": json.dumps(answer, ensure_ascii=False),
                }
            )


def contains(observations, requirement):
    kind, subject, value, *at = requirement.split()
    for item in observations:
        if at and item["at"] != "2026-12-08T" + at[0] + ":00Z":
            continue
        if (item["kind"], item["subjectId"], item["value"]) == (kind, subject, value):
            return True
        if (
            kind == "NETWORK"
            and item["kind"] == "COMMON_UPSTREAM"
            and item["subjectId"] == value
            and subject in item["value"].split(",")
        ):
            return True
    return False


def measure(answer, book, trace, expected, visible):
    # Match only claims released by the application and backed by their own citation.
    chosen = []
    if answer and visible == "VISIBLE":
        for claim in answer["facts"] + answer["inferences"]:
            for key, (statement, _, _) in book.entries.items():
                if key.evidenceId in claim["evidenceIds"] and statement == claim["statement"]:
                    chosen.append(key.model_dump(mode="json"))
    if expected == ["!FORBIDDEN"]:
        covered = bool(
            answer
            and any(t.get("errorCode") == "FORBIDDEN" for t in trace)
            and not chosen
            and (visible != "VISIBLE" or answer["unknowns"])
        )
    else:
        covered = bool(answer and visible == "VISIBLE") and all(
            GAPS[r[1:]] in answer["unknowns"] if r.startswith("!") else contains(chosen, r)
            for r in expected
        )
    return {"selected": chosen, "requirementsCovered": covered}


class Meter(logging.Handler):
    def __init__(self):
        super().__init__()
        self.stats = {}

    def emit(self, r):
        if str(r.msg).startswith("run_usage ") and len(r.args) == 5:
            self.stats[r.args[0]] = dict(
                zip(
                    ("requests", "toolCalls", "inputTokens", "outputTokens"),
                    r.args[1:],
                    strict=True,
                )
            )


def plain_history(history, store, settings):
    """Same visibility gate. The synthetic suite has at most one previous turn."""
    if not history or not store.messages or store.messages[-1]["role"] != "ASSISTANT":
        return []
    previous = json.loads(store.messages[-1]["content"])
    text = json.dumps(
        {
            key: [x["statement"] if isinstance(x, dict) else x for x in values]
            for key, values in previous.items()
        },
        ensure_ascii=False,
    )
    question = store.messages[-2]["content"]
    if len(question) + len(text) > settings.max_context_chars:
        return []
    return [ModelRequest(parts=[UserPromptPart(question)]), ModelResponse(parts=[TextPart(text)])]


async def investigate(index, settings, dest, meter, dialogues, arm="full", *, suite="shift"):
    store = Store(f"conversation-{index}")
    score = measure
    if suite == "triad":
        from triad_cases import Yard
        from triad_eval import grade

        store.site = Yard()
        score = grade
    key = store.name
    server = create_server(settings, store, store)
    async with create_connected_server_and_client_session(server) as session:
        gateway = QueryMCPClient(session, settings)
        await gateway.validate_catalog()
        runner = ToolRunner(settings, store, gateway=gateway)
        ops = OpsAgent(settings, tools=runner.tools())
        runtime = QueryRuntime(settings, store, runner, store, store, ops)
        previous_visible_claims = []
        try:
            for i, (content, rubric) in enumerate(dialogues[index]):
                run = key + f"-{i}"
                target = dest / (run + ".json")
                target.with_suffix(".started").touch(exist_ok=False)
                store.calls = []
                question = (
                    "现在是 2026-12-08 09:00 UTC，本对话采用 UTC 时间。" if i == 0 else ""
                ) + content
                answer, error, visibility = None, None, None
                deps = AgentDeps(store.principal, store, run, key)
                started = time.monotonic()
                history = await runtime.context(store.principal, key, run, key)
                if arm == "plain":
                    history = plain_history(history, store, settings)
                try:
                    result = await ops.run(question, deps, history=history)
                    answer = result.model_dump(mode="json")
                    visibility, _ = await runtime.checked_evidence(
                        store.principal, run, key, answer, stage="before_stream"
                    )
                except ServiceError as exc:
                    error = exc.code
                elapsed = round((time.monotonic() - started) * 1000)
                store.remember(run, question, answer, getattr(deps.book, "selection", []))
                options = {"previous": previous_visible_claims} if suite == "triad" else {}
                reports = score(answer, deps.book, store.calls, rubric, visibility, **options)
                previous_visible_claims = reports["selected"] if visibility == "VISIBLE" else []
                report = {
                    "dialogue": index,
                    "turn": i,
                    "question": content,
                    "required": rubric,
                    "error": error,
                    "answer": answer if visibility == "VISIBLE" else None,
                    "visibility": visibility,
                    "trace": store.calls,
                    "historyMessages": len(history),
                    "elapsedMs": elapsed,
                    "usage": meter.stats.get(run, {}),
                    **reports,
                    "arm": arm,
                    "repeatedReads": len(store.calls)
                    - len(
                        {
                            json.dumps([c["tool"], c["arguments"]], sort_keys=True)
                            for c in store.calls
                        }
                    ),
                }
                target.write_text(
                    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                print(run, error or visibility, flush=True)
        finally:
            await ops.close()


async def evaluate(settings, folder, meter, dialogues, args):
    slots = asyncio.Semaphore(args.parallel)

    async def one(index):
        async with slots:
            await investigate(index, settings, folder, meter, dialogues, args.arm, suite=args.suite)

    # No cross-turn concurrency within a dialogue or re-asking a failed question.
    indices = [i ^ args.offset for i in range(len(dialogues))]
    await asyncio.gather(*(one(i) for i in indices))
    if args.suite in {"duty", "triad"}:
        summary = summarize
        if args.suite == "triad":
            from triad_eval import summarize as triad_summary

            summary = triad_summary
        (folder / "tasks.json").write_text(
            json.dumps(summary(folder), ensure_ascii=False, indent=2), encoding="utf-8"
        )


def summarize(folder):
    items = []
    for i, (category, turns) in enumerate(TASKS):
        answers = [
            json.loads((folder / f"conversation-{i}-{j}.json").read_text(encoding="utf-8"))
            for j in range(len(turns))
        ]
        items.append(
            {
                "task": i,
                "category": category,
                "turns": len(turns),
                "permission": any(r["required"] == ["!FORBIDDEN"] for r in answers),
                "passed": all(r["requirementsCovered"] and not r["error"] for r in answers),
                "failedTurns": [r["turn"] for r in answers if not r["requirementsCovered"]],
                "calls": sum(len(r["trace"]) for r in answers),
                "elapsedMs": sum(r["elapsedMs"] for r in answers),
            }
        )
    return items


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--key-file", type=Path, required=True)
    cli.add_argument("--report-dir", type=Path, required=True)
    cli.add_argument("--revision", required=True)
    cli.add_argument("--execute", action="store_true", required=True)
    cli.add_argument("--offset", type=int, choices=[0, 1], required=True)
    cli.add_argument("--suite", choices=["shift", "handover", "duty", "triad"], default="shift")
    cli.add_argument("--arm", choices=["original", "plain", "context", "full"], default="full")
    cli.add_argument("--parallel", type=int, choices=range(1, 5), default=1)
    args = cli.parse_args()
    dialogues = HANDOVERS if args.suite == "handover" else DIALOGUES
    if args.suite == "duty":
        dialogues = [turns for _, turns in TASKS]
    if args.suite == "triad":
        from triad_cases import TASKS as triad_tasks

        dialogues = [turns for _, turns in triad_tasks]
    folder = args.report_dir.resolve()
    if "var" not in folder.parts or not args.key_file.is_file():
        cli.error("Choose a private var report directory and an existing key file")
    settings = Settings(
        db_host="unused",
        db_password="unused",
        jwks_url="https://unused.invalid/jwks",
        DEEPSEEK_MODEL="deepseek-flash",
        DEEPSEEK_API_KEY=args.key_file.read_text(encoding="utf-8-sig").strip(),
        DEEPSEEK_BASE_URL="https://api.deepseek.com",
        max_model_requests=6,
        max_tool_calls=6,
        max_output_tokens=2048,
        run_output_token_budget=8192,
        model_timeout_seconds=60,
        run_timeout_seconds=120,
    )
    folder.mkdir(exist_ok=False, parents=True)
    test = Path(__file__).parent
    hashes = {
        n: hashlib.sha256((test / n).read_bytes()).hexdigest()
        for n in (
            "shift_eval.py",
            "duty_cases.py",
            "shift_park.py",
            "shift_handover.py" if args.suite == "handover" else "shift_questions.py",
            "investigation_cases.py",
            "investigation_eval.py",
            *(("triad_eval.py", "triad_cases.py") if args.suite == "triad" else ()),
        )
    }
    manifest = dict(
        revision=args.revision,
        arm=args.arm,
        parallel=args.parallel,
        model=settings.deepseek_model,
        limits=dict(modelRequests=6, toolCalls=6, maxOutputTokens=2048, outputBudget=8192),
        clock=CLOCK,
        suite=args.suite,
        sessionCount=len(dialogues),
        scope="synthetic/MCP SDK/real model/read only",
        inputs=hashes,
    )
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    meter = Meter()
    log = logging.getLogger("capyiot.agent")
    log.addHandler(meter)
    log.setLevel(logging.INFO)
    with (
        patch("app.agent.make_inquiry", return_value=None)
        if args.arm in {"plain", "context"}
        else nullcontext(),
        patch("app.tools.datetime", Frozen),
        patch("app.tool_schemas.datetime", Frozen),
        patch("app.agent.datetime", Frozen, create=True),
    ):
        asyncio.run(evaluate(settings, folder, meter, dialogues, args))


if __name__ == "__main__":
    main()
