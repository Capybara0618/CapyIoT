"""One user-initiated, bounded read-only Run per POST stream; no worker or task bus."""

import asyncio
import json
import logging
import re
import time
from collections import defaultdict
from datetime import UTC, datetime

from starlette.concurrency import run_in_threadpool

from app.agent import AgentDeps
from app.dialogue import history_messages
from app.errors import ServiceError

LOG = logging.getLogger("capyiot.agent.runtime")


_DEVICE_ID = re.compile(
    r"(?<![^\s，、（,])[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}(?=$|[\s，。；、）,])",
    re.IGNORECASE,
)


def display_answer(answer, references):
    """Resolve names only in the viewer's copy, after the citation access check."""
    names, owners, sources = defaultdict(set), defaultdict(set), defaultdict(set)
    for ref in references:
        for obj in ref.get("sourceObjects", []):
            name = obj.get("currentName")
            if obj.get("sourceType") != "DEVICE" or not name:
                continue
            identity = obj["sourceId"]
            names[identity].add(name)
            owners[name].add(identity)
            sources[identity].add(ref["evidenceId"])

    def present(claim):
        def label(match):
            identity = match.group()
            if len(names[identity]) != 1 or sources[identity].isdisjoint(claim["evidenceIds"]):
                return identity
            name = next(iter(names[identity]))
            if len(owners[name]) > 1 or not re.fullmatch(r"[\w \-（）()·]{1,80}", name):
                return identity
            return f"「{name}」"

        text = claim["statement"]
        # Do not rewrite a technician's quoted findings or expand beyond the API limit.
        if "“" in text or text.startswith("匹配到设备"):
            return claim
        rendered = _DEVICE_ID.sub(label, text)
        return {**claim, "statement": rendered} if len(rendered) <= 2000 else claim

    return {
        **answer,
        **{key: [present(c) for c in answer[key]] for key in ("facts", "inferences") if key in answer},
    }


def public_reference(row, claims):
    reference = {
        key: value
        for key, value in row.items()
        if key not in {"arguments", "authorizationVersion", "resultHash", "selection"}
    }
    # The card order is metadata about displayed claims, never a new source.
    subjects = {
        item["subjectId"] for item in row.get("observations", [])
        if item.get("subjectId") and item.get("kind") not in {"PAGE", "RESULT_COUNT"}
    }
    order = []
    for item in row.get("selection", []):
        position = item.get("position")
        if (
            type(position) is int and 0 <= position < len(claims)
            and item.get("evidenceId") == row["evidenceId"]
            and row["evidenceId"] in claims[position]["evidenceIds"]
            and item.get("subjectId") in subjects
        ):
            order.append({"position": position, "subjectId": item["subjectId"]})
    if order:
        reference["displayOrder"] = order
    return reference


class QueryRuntime:
    def __init__(self, settings, repository, tools, business, auth, agent):
        self.settings, self.repository, self.tools = settings, repository, tools
        self.business, self.auth, self.agent = business, auth, agent
        self.tasks = {}

    async def checked_evidence(self, principal, run_id, correlation, answer, *, stage="read"):
        evidence = await run_in_threadpool(self.repository.evidence, principal.user_id, run_id)
        started = time.monotonic()
        try:
            async with asyncio.timeout(min(self.settings.run_timeout_seconds, 20)):
                status = await self.tools.visibility_status(
                    evidence, principal, self.business, correlation
                )
        except TimeoutError:
            status = "RECHECK_UNAVAILABLE"
        # Do not disclose a historical answer if just one of its original
        # citations disappeared while the remaining references still pass.
        if status == "VISIBLE":
            present = {item["evidenceId"] for item in evidence}
            if any(
                not claim.get("evidenceIds") or not set(claim["evidenceIds"]) <= present
                for section in ("facts", "inferences")
                for claim in answer.get(section, [])
            ):
                status = "REDACTED_BY_CURRENT_AUTHORIZATION"
        LOG.info(
            "evidence_recheck run=%s stage=%s references=%s status=%s latency_ms=%s",
            run_id,
            stage,
            len(evidence),
            status,
            round((time.monotonic() - started) * 1000),
        )
        if status != "VISIBLE":
            return status, []
        if stage == "context":
            # Internal only. dialogue.history_messages applies an allowlist.
            return status, evidence
        claims = []
        if stage == "read":
            claims = [*answer.get("facts", []), *answer.get("inferences", [])]
        return status, [public_reference(row, claims) for row in evidence]

    async def visible_run(self, principal, run_id, correlation):
        view = await run_in_threadpool(self.repository.run_view, principal.user_id, run_id)
        view["contentStatus"], view["evidenceReferences"] = "VISIBLE", []
        if view["answer"] is not None:
            view["contentStatus"], view["evidenceReferences"] = await self.checked_evidence(
                principal, run_id, correlation, view["answer"]
            )
            if view["contentStatus"] != "VISIBLE":
                view["answer"] = None
            else:
                view["answer"] = display_answer(view["answer"], view["evidenceReferences"])
        return view

    async def history(
        self, principal, conversation_id, correlation, after, size, before=None, latest=False
    ):
        view = await run_in_threadpool(
            self.repository.history, principal.user_id, conversation_id, after, size, before, latest
        )
        # One authorization recheck per Run, shared by the user/assistant pair.
        limit = asyncio.Semaphore(3)

        async def current(run_id):
            async with limit:
                return run_id, await self.visible_run(principal, run_id, correlation)

        ids = {message["runId"] for message in view["messages"] if message["runId"]}
        runs = dict(await asyncio.gather(*(current(run_id) for run_id in ids)))
        for message in view["messages"]:
            message["messageSeq"] = message["sequence"]
            run = runs.get(message["runId"])
            message["run"] = run
            if message["role"] == "ASSISTANT" and run:
                message["content"] = (
                    json.dumps(run["answer"], ensure_ascii=False) if run["answer"] else None
                )
                message["contentStatus"] = run["contentStatus"]
        return view

    async def context(self, principal, conversation_id, run_id, correlation):
        if self.settings.max_context_messages < 2 or not self.settings.max_context_chars:
            return []
        rows = await run_in_threadpool(
            self.repository.recent_messages,
            principal.user_id,
            conversation_id,
            self.settings.max_context_messages + 1,
        )
        rows = [row for row in rows if row["runId"] != run_id]
        turns = []
        # A failed, cancelled or hidden intervening question breaks the chain.
        # A user message alone must not revive another target or draft request.
        while len(rows) >= 2:
            response, question = rows.pop(), rows.pop()
            previous = response["runId"]
            if (
                not previous or response["role"] != "ASSISTANT" or question["role"] != "USER"
                or question["runId"] != previous
            ):
                break
            answer = json.loads(response["content"])
            status, refs = await self.checked_evidence(
                principal, previous, correlation, answer, stage="context"
            )
            if status != "VISIBLE":
                break
            turns.append({
                "contentStatus": status,
                "question": question["content"],
                "answer": answer,
                "evidenceReferences": refs,
                "selection": [item for ref in refs for item in ref.get("selection", [])],
            })
        return history_messages(list(reversed(turns)), self.settings)

    async def cancel(self, principal, run_id):
        view = await run_in_threadpool(self.repository.run_view, principal.user_id, run_id)
        if view["status"] in {"CREATED", "RUNNING", "PLANNING"}:
            await run_in_threadpool(
                self.repository.finish_run,
                principal.user_id,
                run_id,
                "CANCELLED",
                None,
                "USER_CANCELLED",
            )
            task = self.tasks.get(run_id)
            if task:
                task.cancel()

    async def stream(self, request, principal, run_id, conversation_id, content):
        queue = asyncio.Queue(maxsize=64)

        async def emit(name, data):
            await queue.put((name, data))

        async def execute():
            try:
                await run_in_threadpool(
                    self.repository.begin_run,
                    principal.user_id,
                    run_id,
                    self.settings.run_timeout_seconds,
                )
                await emit(
                    "step.started",
                    {"stepType": "QUERY_ANALYSIS", "summary": "查询当前授权范围内的业务证据"},
                )
                async with asyncio.timeout(self.settings.run_timeout_seconds):
                    current = await self.auth.authenticate(
                        principal.token, request.state.correlation_id
                    )
                    history = await self.context(
                        current, conversation_id, run_id, request.state.correlation_id
                    )
                    deps = AgentDeps(
                        current, self.business, run_id, request.state.correlation_id, emit=emit
                    )
                    answer = await self.agent.run(content, deps, history=history)
                    # Check access before committing the terminal state. A recheck that
                    # exhausts the run budget must not leave a completed run and a failed SSE.
                    current = await self.auth.authenticate(
                        principal.token, request.state.correlation_id
                    )
                    serialized = answer.model_dump(mode="json")
                    visibility, references = await self.checked_evidence(
                        current,
                        run_id,
                        request.state.correlation_id,
                        serialized,
                        stage="before_stream",
                    )
                    status = "PARTIAL_SUCCEEDED" if deps.incomplete else "SUCCEEDED"
                    message = await run_in_threadpool(
                        self.repository.finish_run, current.user_id, run_id, status, serialized,
                        selection=deps.book.selection,
                    )
                    terminal = await run_in_threadpool(
                        self.repository.run_view, current.user_id, run_id
                    )
                    if terminal["status"] == "CANCELLED":
                        await emit("run.cancelled", {})
                        return
                    # Apply the same disclosure check to SSE as to history and replay.
                    # Keep the structured event shape even when no text can be shared.
                    released = (
                        display_answer(serialized, references)
                        if visibility == "VISIBLE"
                        else {
                            "facts": [],
                            "inferences": [],
                            "recommendations": [],
                            "unknowns": ["本次回答暂无可复核的来源，请刷新对话核对。"],
                        }
                    )
                    await emit(
                        "answer.delta", {"contentDelta": json.dumps(released, ensure_ascii=False)}
                    )
                    if terminal["draftId"] and visibility == "VISIBLE":
                        draft = await run_in_threadpool(
                            self.repository.draft, current.user_id, terminal["draftId"]
                        )
                        if draft["status"] == "PENDING_CONFIRMATION":
                            await emit(
                                "draft.ready",
                                {
                                    "draftId": draft["draftId"],
                                    "draftRevision": draft["revision"],
                                    "draftStatus": draft["status"],
                                    "contentHash": draft["contentHash"],
                                    "draftSummary": draft["summary"],
                                },
                            )
                    await emit(
                        "run.completed", {"status": terminal["status"], "answerMessageId": message}
                    )
            except asyncio.CancelledError:
                await run_in_threadpool(
                    self.repository.finish_run,
                    principal.user_id,
                    run_id,
                    "CANCELLED",
                    None,
                    "CLIENT_DISCONNECTED_OR_CANCELLED",
                )
                raise
            except (ServiceError, TimeoutError) as error:
                code = error.code if isinstance(error, ServiceError) else "RUN_TIMEOUT"
                await run_in_threadpool(
                    self.repository.finish_run,
                    principal.user_id,
                    run_id,
                    "TIMED_OUT" if "TIMEOUT" in code or "BUDGET" in code else "FAILED",
                    None,
                    code,
                )
                await emit(
                    "run.failed",
                    {
                        "errorCode": code,
                        "safeMessage": "查询未完成，请查看运行状态；不能据此判断没有异常",
                    },
                )
            except Exception as error:
                LOG.error(
                    "run_failed correlation=%s run=%s category=%s",
                    request.state.correlation_id,
                    run_id,
                    type(error).__name__,
                )
                await run_in_threadpool(
                    self.repository.finish_run,
                    principal.user_id,
                    run_id,
                    "FAILED",
                    None,
                    "INTERNAL_ERROR",
                )
                await emit(
                    "run.failed",
                    {"errorCode": "INTERNAL_ERROR", "safeMessage": "运行失败，请稍后重试"},
                )

        task = asyncio.create_task(execute())
        self.tasks[run_id] = task
        sequence = 0

        def event(name, values):
            nonlocal sequence
            sequence += 1
            payload = {
                **values,
                "runId": run_id,
                "seq": sequence,
                "occurredAt": datetime.now(UTC).isoformat(),
            }
            return f"id: {sequence}\nevent: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        try:
            yield event("run.started", {"conversationId": conversation_id})
            while True:
                if await request.is_disconnected():
                    break
                try:
                    name, values = await asyncio.wait_for(queue.get(), timeout=2)
                except TimeoutError:
                    if task.done():
                        view = await run_in_threadpool(
                            self.repository.run_view, principal.user_id, run_id
                        )
                        yield event(
                            "run.cancelled" if view["status"] == "CANCELLED" else "run.failed", {}
                        )
                        break
                    yield ": keep-alive\n\n"
                    continue
                yield event(name, values)
                if name in {"run.completed", "run.failed", "run.cancelled"}:
                    break
        finally:
            if not task.done():
                task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            # The socket may close immediately after run.started, before execute() enters its try block.
            # A read-only Run must still become terminal; completed Runs remain unchanged.
            await asyncio.shield(
                run_in_threadpool(
                    self.repository.finish_run,
                    principal.user_id,
                    run_id,
                    "CANCELLED",
                    None,
                    "STREAM_ENDED_BEFORE_COMPLETION",
                )
            )
            self.tasks.pop(run_id, None)

    async def close(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def recover_expired(self):
        while True:
            try:
                await run_in_threadpool(self.repository.expire_runs)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                LOG.warning("run_recovery_deferred category=%s", type(error).__name__)
            await asyncio.sleep(5)
