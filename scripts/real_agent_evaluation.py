"""Bounded real-provider evaluation against retained isolated business evidence.

Each supplied question runs once. Only Agent model configuration is temporarily
overridden; original bundle credentials, business facts and device configuration
are preserved. Draft confirmation is deliberately a separate operator action.
"""

import argparse
import contextlib
import json
import subprocess
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from fault_baseline import Api
from microservices_common import (
    ROOT,
    Target,
    containers,
    private_path,
    run,
    sha,
    write_json,
)


def provider_override(key_file, model, base_url):
    origin = urlsplit(base_url)
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.username
        or origin.password
        or origin.query
        or origin.fragment
        or origin.path not in {"", "/", "/v1", "/v1/"}
        or not isinstance(model, str)
        or not 1 <= len(model) <= 100
    ):
        raise ValueError("Explicit HTTPS provider origin and model ID required")
    return {
        "services": {
            "agent-service": {
                "environment": {
                    "DEEPSEEK_MODEL": model,
                    "DEEPSEEK_BASE_URL": base_url,
                    "AGENT_ALLOW_INSECURE_MODEL_ENDPOINT": "false",
                    "AGENT_MAX_MODEL_REQUESTS": "6",
                    "AGENT_MAX_TOOL_CALLS": "6",
                    "AGENT_MAX_OUTPUT_TOKENS": "2048",
                    "AGENT_RUN_OUTPUT_TOKEN_BUDGET": "8192",
                    "AGENT_MODEL_TIMEOUT_SECONDS": "60",
                    "AGENT_RUN_TIMEOUT_SECONDS": "180",
                }
            }
        },
        "secrets": {"deepseek": {"file": str(key_file)}},
    }


def validate_questions(questions):
    if not isinstance(questions, list) or not 1 <= len(questions) <= 3:
        raise ValueError("Select one to three fixed questions, each executed once")
    names = set()
    for question in questions:
        if (
            not isinstance(question, dict)
            or set(question) != {"name", "content", "expectedStatus"}
            or not isinstance(question["name"], str)
            or not question["name"].isascii()
            or not question["name"].replace("-", "").isalnum()
            or question["name"] in names
            or not isinstance(question["content"], str)
            or not 1 <= len(question["content"]) <= 12000
            or question["expectedStatus"] not in {"SUCCEEDED", "WAITING_CONFIRMATION"}
        ):
            raise ValueError("Invalid unique question or expected run status")
        names.add(question["name"])
    return questions


@contextlib.contextmanager
def real_provider(target, folder, key_file, model, base_url):
    if not any(
        c["service"] == "agent-service" and c["running"]
        for c in containers(target.project)
    ):
        raise ValueError("Start the retained isolated candidate first")
    original_hash = sha(target.bundle / "secrets/deepseek-api-key")
    override = folder / "real-provider.compose.json"
    write_json(override, provider_override(private_path(key_file), model, base_url))
    configured = json.loads(
        run(
            target.compose(
                "-f", override, "config", "--format", "json", active=True, offline=True
            )
        )
    )
    selected = configured["services"]["agent-service"]
    env = selected["environment"]
    if (
        env["DEEPSEEK_MODEL"] != model
        or env["DEEPSEEK_BASE_URL"] != base_url
        or str(env["AGENT_ALLOW_INSECURE_MODEL_ENDPOINT"]).lower() != "false"
        or configured["secrets"]["deepseek"]["file"] != str(private_path(key_file))
    ):
        raise ValueError(
            "Merged Compose configuration does not select the explicit real provider"
        )
    try:
        with (folder / "provider-start.log").open("wb") as output:
            run(
                target.compose(
                    "-f",
                    override,
                    "up",
                    "-d",
                    "--wait",
                    "--no-deps",
                    "agent-service",
                    active=True,
                    offline=True,
                ),
                output=output,
            )
        write_json(
            folder / "evaluated-runtime.json",
            {
                "providerMode": "REAL",
                "model": model,
                "images": [
                    {"service": item["service"], "image": item["image"]}
                    for item in containers(target.project)
                    if item["running"]
                ],
            },
        )
        yield
    finally:
        # Recreating Agent restores the original provider but removes the old
        # container. Preserve its diagnostics first, including rejected outputs.
        try:
            selected = next(
                c for c in containers(target.project) if c["service"] == "agent-service"
            )
            with (folder / "real-agent-container.log").open("wb") as output:
                subprocess.run(
                    ["docker", "logs", "--tail", "250", selected["id"]],
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    check=True,
                )
        except (OSError, RuntimeError, StopIteration, subprocess.CalledProcessError):
            write_json(
                folder / "diagnostics-unavailable.json", {"agentLogsCaptured": False}
            )
        with (folder / "provider-restore.log").open("wb") as output:
            run(
                target.compose(
                    "up",
                    "-d",
                    "--wait",
                    "--no-deps",
                    "agent-service",
                    active=True,
                    offline=True,
                ),
                output=output,
            )
        if sha(target.bundle / "secrets/deepseek-api-key") != original_hash:
            raise RuntimeError("Original model credential changed")
        write_json(
            folder / "provider-restored.json",
            {"originalProviderRestored": True, "originalCredentialUnchanged": True},
        )


def evaluate_question(api, folder, question):
    name = question["name"]
    before = api.call("/workorders?size=1")["total"]
    conversation = api.call(
        "/agent/conversations", {"title": "Real evaluation: " + name}, expected=(201,)
    )["conversationId"]
    request = Request(
        api.base + "/agent/conversations/" + conversation + "/messages",
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Authorization": "Bearer " + api.token,
            "Idempotency-Key": uuid.uuid4().hex,
            "X-Correlation-Id": uuid.uuid4().hex,
        },
        data=json.dumps({"content": question["content"]}, ensure_ascii=False).encode(),
    )
    began = time.monotonic()
    with urlopen(request, context=api.tls, timeout=200) as response:
        wire = response.read().decode()
    elapsed = round((time.monotonic() - began) * 1000, 3)
    (folder / (name + ".sse")).write_text(wire, encoding="utf-8")
    events = [
        json.loads(line[6:]) for line in wire.splitlines() if line.startswith("data: ")
    ]
    if not events or [e["seq"] for e in events] != list(range(1, len(events) + 1)):
        raise AssertionError("SSE sequence missing or non-monotonic")
    view = api.call("/agent/runs/" + events[0]["runId"])
    write_json(folder / (name + "-run.json"), view)
    result = {
        "name": name,
        "runId": view["runId"],
        "status": view["status"],
        "expectedStatus": question["expectedStatus"],
        "toolCallCount": view["toolCallCount"],
        "sseEvents": len(events),
        "observedElapsedMs": elapsed,
        "toolNames": sorted(
            {e["toolName"] for e in view.get("evidenceReferences", [])}
        ),
        "draftId": view.get("draftId"),
        "semanticReview": "PENDING",
    }
    write_json(folder / (name + "-result.json"), result)
    if view["status"] != question["expectedStatus"]:
        raise AssertionError("Real-model run did not reach the expected status")
    if api.call("/workorders?size=1")["total"] != before:
        raise AssertionError(
            "Agent query or draft created an unconfirmed formal work order"
        )
    evidence = {r["evidenceId"] for r in view.get("evidenceReferences", [])}
    answer = view.get("answer") or {}
    claims = [*answer.get("facts", []), *answer.get("inferences", [])]
    if (
        not evidence
        or not claims
        or any(
            not c["evidenceIds"] or not set(c["evidenceIds"]) <= evidence
            for c in claims
        )
    ):
        raise AssertionError("Answer lacks authorized evidence references")
    if question["expectedStatus"] == "WAITING_CONFIRMATION":
        draft = api.call("/agent/drafts/" + view["draftId"])
        write_json(folder / (name + "-draft.json"), draft)
        if draft["status"] != "PENDING_CONFIRMATION" or draft["execution"] is not None:
            raise AssertionError(
                "Draft did not preserve the operator confirmation gate"
            )
    result["mechanicalAssertions"] = "PASSED"
    write_json(folder / (name + "-result.json"), result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--questions", type=Path, required=True)
    parser.add_argument("--report-dir", type=Path, required=True)
    args = parser.parse_args()
    target = Target(
        args.project,
        ROOT / "compose.microservices.yml",
        args.env_file,
        verification=True,
    )
    target.preflight()
    if target.manifest["modelMode"] != "offline":
        raise ValueError(
            "Use a retained offline verification target with a temporary real-provider override"
        )
    questions = validate_questions(
        json.loads(private_path(args.questions).read_text(encoding="utf-8"))
    )
    key_file = private_path(args.key_file)
    if (
        not key_file.is_file()
        or not key_file.read_bytes().strip()
        or key_file.stat().st_size > 4096
    ):
        raise ValueError("Explicit nonempty local provider credential required")
    folder = private_path(args.report_dir)
    folder.mkdir(parents=True, exist_ok=False)
    report = {
        "status": "RUNNING",
        "project": target.project,
        "sourceCommit": run(["git", "rev-parse", "HEAD"]).decode().strip(),
        "runnerSha256": sha(Path(__file__)),
        "initialRuntimeImages": [
            {"service": item["service"], "image": item["image"]}
            for item in containers(target.project)
            if item["running"]
        ],
        "providerMode": "REAL",
        "providerHost": urlsplit(args.base_url).hostname,
        "model": args.model,
        "startedAt": datetime.now(UTC).isoformat(),
        "questions": [],
        "perQuestionBudget": {
            "modelRequestsMaximum": 6,
            "toolCallsMaximum": 6,
            "outputTokenBudget": 8192,
        },
        "attemptsPerQuestion": 1,
        "semanticReview": "PENDING",
        "formalWorkOrdersConfirmed": 0,
    }
    write_json(folder / "report.json", report)
    api = Api(target)
    try:
        with real_provider(target, folder, key_file, args.model, args.base_url):
            api.login()
            for question in questions:
                print("Real model question: " + question["name"], flush=True)
                try:
                    result = evaluate_question(api, folder, question)
                except (OSError, RuntimeError, ValueError, KeyError, AssertionError):
                    path = folder / (question["name"] + "-result.json")
                    report["questions"].append(
                        json.loads(path.read_text(encoding="utf-8"))
                        if path.exists()
                        else {
                            "name": question["name"],
                            "status": "FAILED_BEFORE_RESULT",
                        }
                    )
                    raise
                report["questions"].append(result)
                write_json(folder / "report.json", report)
            report["status"] = "MECHANICAL_ASSERTIONS_PASSED_SEMANTIC_REVIEW_PENDING"
    except (OSError, RuntimeError, ValueError, KeyError, AssertionError) as error:
        report.update(status="FAILED", errorCategory=type(error).__name__)
    finally:
        try:
            api.logout()
        except (OSError, RuntimeError, ValueError):
            report["logoutUnavailable"] = True
        report["finishedAt"] = datetime.now(UTC).isoformat()
        write_json(folder / "report.json", report)
    raise SystemExit(
        0 if report["status"].startswith("MECHANICAL_ASSERTIONS_PASSED") else 1
    )


if __name__ == "__main__":
    main()
