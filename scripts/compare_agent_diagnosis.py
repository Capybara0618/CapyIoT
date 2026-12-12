"""Paired real-model evaluation on fixed, synthetic read-only MCP observations.

Only question text and tool outputs reach the provider. Never submit candidate
answers, reference labels, operator credentials or snapshots from a live site.
Use the agent-service virtual environment. Keep outcomes for every first attempt.
"""

import argparse
import hashlib
import json
import logging
import os
import random
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from microservices_common import ROOT, private_path, sha, write_json


def identity(row):
    return hashlib.sha256(
        json.dumps(row, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def versions(index):
    return ("before", "after") if index % 2 == 0 else ("after", "before")


def load_inputs(directory):
    import runpy

    return runpy.run_path(str(directory / "tests/investigation_cases.py"))["cases"](
        "acceptance"
    )


def verify_inputs(old, new):
    if not old or len(new) > 30 or len({case["name"] for case in new}) != len(new):
        raise ValueError("Expected up to 30 unique assessment tasks")
    if identity(old) != identity(new):
        raise ValueError(
            "The two versions must share frozen inputs, labels and ordering"
        )
    for row in new:
        if not row["name"].isascii() or not row["name"].replace("-", "").isalnum():
            raise ValueError("Invalid task ID")
    return identity(new)


def tree_hash(directory):
    paths = [
        p
        for p in (directory / "app").rglob("*")
        if p.is_file() and p.suffix in {".py", ".md", ".json", ".txt"}
    ]
    paths += [directory / "tests" / f"investigation_{s}.py" for s in ("cases", "eval")]
    return identity({p.relative_to(directory).as_posix(): sha(p) for p in paths})


class Usage(logging.Handler):
    def __init__(self):
        super().__init__()
        self.counts = {}

    def emit(self, record):
        if str(record.msg).startswith("run_usage ") and len(record.args) == 5:
            self.counts = dict(
                zip(
                    ("modelRequests", "toolCalls", "inputTokens", "outputTokens"),
                    record.args[1:],
                    strict=True,
                )
            )


def worker(directory, key_file, model, output):
    import asyncio

    sys.path[:0] = [str(directory / "tests"), str(directory)]
    from investigation_eval import Settings, run_case

    tasks = {item["name"]: item for item in load_inputs(directory)}
    usage = Usage()
    logger = logging.getLogger("capyiot.agent")
    logger.setLevel(logging.INFO)
    logger.addHandler(usage)
    settings = Settings(
        db_host="unused",
        db_password="unused",
        jwks_url="https://unused.invalid/jwks",
        DEEPSEEK_MODEL=model,
        DEEPSEEK_API_KEY=key_file.read_text(encoding="utf-8-sig").strip(),
        DEEPSEEK_BASE_URL="https://api.deepseek.com",
        max_model_requests=6,
        max_tool_calls=6,
        max_output_tokens=2048,
        run_output_token_budget=8192,
        model_timeout_seconds=60,
        run_timeout_seconds=180,
    )
    for name in sys.stdin:
        task = tasks[name.strip()]
        name = task["name"]
        marker = output / (name + ".started")
        marker.touch(exist_ok=False)
        usage.counts = {}
        start = time.monotonic()
        # Identical clock and availability constraints for both versions. The model
        # chooses tools freely; an unrecorded query is never proof of absence.
        question = "当前为 2026-12-08 09:00 UTC。以下标识可直接用作查询 ID，查询范围以本次快照为准。"
        request = {**task, "content": question + task["content"]}
        try:
            result = asyncio.run(run_case(request, settings, offline=False))
        except Exception as exc:  # noqa: BLE001 - isolate each first attempt, never log provider details
            result = {"name": name, "status": "FAILED", "errorCode": type(exc).__name__}
        result.update(
            inputHash=identity(task),
            usage=usage.counts,
            wallMs=round(1000 * (time.monotonic() - start)),
        )
        write_json(output / (name + ".json"), result)
        print("SAVED " + name, flush=True)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def process_pair(batch, directories, output, key, model, start_index):
    # Separate processes keep the MCP clock and model instances isolated.
    children = {}
    try:
        for version, directory in directories.items():
            children[version] = subprocess.Popen(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    __file__,
                    "_worker",
                    str(directory),
                    str(key),
                    model,
                    str(output / version),
                ],
                cwd=ROOT,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                env={**os.environ, "PYDANTIC_AI_NO_BANNER": "1"},
            )
        for idx, row in enumerate(batch, start_index):
            name = row["name"]
            for version in versions(idx):
                target = output / version / (name + ".json")
                if target.exists():
                    if read(target)["inputHash"] != identity(row):
                        raise ValueError("Cannot reuse incompatible result")
                    continue
                proc = children[version]
                if target.with_suffix(".started").exists():
                    raise RuntimeError(
                        "Incomplete first attempt; inspect before continuing"
                    )
                proc.stdin.write(name + "\n")
                proc.stdin.flush()
                while True:
                    line = proc.stdout.readline()
                    if not line:
                        raise RuntimeError("Worker exited before result was persisted")
                    if line.strip() == "SAVED " + name:
                        break
                print(version, name, read(target)["status"], flush=True)
    finally:
        for child in children.values():
            child.stdin.close()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait()


def blind_cards(inputs, outputs, seed):
    cards, mapping = [], {}
    order = [(row, version) for row in inputs for version in ("before", "after")]
    random.Random(seed).shuffle(order)
    for index, (row, version) in enumerate(order, 1):
        name = row["name"]
        result = outputs[version][name]
        ref = f"q{index:03d}"
        mapping[ref] = [version, name]
        cards.append(
            {
                "ref": ref,
                "question": row["content"],
                "requiredFacts": row["requiredFacts"],
                "forbiddenClaims": row["forbiddenClaims"],
                "expectedRefusal": row["expectedRefusal"],
                "allowedActions": row["allowedActions"],
                "observations": row["observations"],
                "answer": result.get("answer"),
                "trace": result.get("trace", []),
                "references": result.get("evidenceReferences", []),
                "error": result.get("errorCode"),
            }
        )
    return cards, mapping


def score(outputs, mapping, grades):
    if set(mapping) != set(grades) or len(mapping) != 2 * len(outputs["before"]):
        raise ValueError("Missing or duplicate review")
    verdicts = {"before": {}, "after": {}}
    for ref, (version, name) in mapping.items():
        row = grades[ref]
        passed = row["verdict"] == "PASS"
        if row["verdict"] not in {
            "PASS",
            "MISSING",
            "UNSUPPORTED",
            "OVER_REFUSAL",
            "FAILED",
        }:
            raise ValueError("Unrecognized review outcome")
        if not row["reason"].strip() or name in verdicts[version]:
            raise ValueError("A unique documented verdict is required")
        result = outputs[version][name]
        if passed and (not result.get("answer") or result["status"] == "FAILED"):
            raise ValueError("An unavailable answer cannot pass")
        verdicts[version][name] = row
    if set(verdicts["before"]) != set(verdicts["after"]):
        raise ValueError("Unmatched pairs")
    counts = {
        v: Counter(r["verdict"] for r in rows.values()) for v, rows in verdicts.items()
    }
    pairs = Counter(
        tuple(verdicts[v][name]["verdict"] == "PASS" for v in ("before", "after"))
        for name in verdicts["before"]
    )
    return {
        "counts": counts,
        "improved": pairs[False, True],
        "regressed": pairs[True, False],
        "bothPassed": pairs[True, True],
        "bothFailed": pairs[False, False],
        "rows": verdicts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--grades", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    output = private_path(args.report_dir)
    directories = {
        "before": private_path(args.baseline),
        "after": ROOT / "agent-service",
    }
    inputs = load_inputs(directories["after"])
    input_hash = verify_inputs(load_inputs(directories["before"]), inputs)
    fingerprint = {
        "model": args.model,
        "inputs": input_hash,
        "runner": sha(Path(__file__)),
        "source": {k: tree_hash(v) for k, v in directories.items()},
        "scope": "REAL_MODEL_SYNTHETIC_MCP_SNAPSHOTS",
        "tasks": len(inputs),
        "maxModelRequestsPerTask": 6,
        "maxToolsPerTask": 6,
        "maxOutputBudgetPerTask": 8192,
    }
    if args.grades:
        if args.execute:
            parser.error("Review never calls the model")
        if read(output / "manifest.json")["inputs"] != input_hash:
            raise ValueError("The review set has changed")
    elif not args.execute:
        print(json.dumps(fingerprint))
        return
    else:
        if not args.key_file:
            parser.error("Provide a local key file")
        key = private_path(args.key_file)
        if not (0 < key.stat().st_size <= 4096):
            raise ValueError("Invalid key file")
        for name in directories:
            (output / name).mkdir(parents=True, exist_ok=True)
        manifest = output / "manifest.json"
        if manifest.exists() and read(manifest) != fingerprint:
            raise ValueError("Changed input or source in an existing evaluation")
        write_json(manifest, fingerprint)
        # One paired batch per worker pair, at most three cases per batch.
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [
                pool.submit(
                    process_pair,
                    inputs[i : i + 3],
                    directories,
                    output,
                    key,
                    args.model,
                    i,
                )
                for i in range(0, len(inputs), 3)
            ]
            for job in jobs:
                job.result()
    outputs = {
        v: {
            item["name"]: read(output / v / (item["name"] + ".json")) for item in inputs
        }
        for v in directories
    }
    if args.grades:
        write_json(
            output / "scored.json",
            score(
                outputs, read(output / "mapping.json"), read(private_path(args.grades))
            ),
        )
        return
    summary = {}
    for v, rows in outputs.items():
        usage = Counter()
        for item in rows.values():
            usage.update(item["usage"])
        summary[v] = {
            "usage": usage,
            "status": Counter(item["status"] for item in rows.values()),
            "wallMs": sum(item["wallMs"] for item in rows.values()),
        }
    cards, mapping = blind_cards(inputs, outputs, int(input_hash[:12], 16))
    write_json(output / "metrics.json", summary)
    write_json(output / "blind.json", cards)
    write_json(output / "mapping.json", mapping)


if __name__ == "__main__":
    if sys.argv[1:2] == ["_worker"]:
        _, _, source, secret, model_id, folder = sys.argv
        worker(
            Path(source),
            private_path(Path(secret)),
            model_id,
            private_path(Path(folder)),
        )
    else:
        main()
