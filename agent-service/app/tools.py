import asyncio
import logging
import time
import uuid
from datetime import UTC, datetime

from pydantic import ValidationError
from pydantic_ai import Tool
from starlette.concurrency import run_in_threadpool

from app import tool_schemas as s
from app.business_queries import CONTRACTS, BusinessQueries
from app.errors import ServiceError
from app.repository import fingerprint

LOG = logging.getLogger("capyiot.agent.tools")


def model_view(result, *, for_draft=False):
    """Compact the SDK tool reply only. Full proofs and the MCP contract stay unchanged."""
    def compact(value):
        if isinstance(value, list):
            return [compact(item) for item in value]
        if isinstance(value, dict):
            return {k: compact(v) for k, v in value.items() if v is not None and v != ""}
        return value

    view = compact(result)
    if for_draft and result["toolName"] in {"query_devices", "get_device_detail"}:
        # Keep the join key for validated commands. Asset codes may encode serial
        # numbers and are unnecessary in a technician's task description.
        data = view.get("data") or {}
        for device in data.get("items", [data]):
            if device.get("name"):
                device.pop("assetCode", None)
    for ref in view.get("evidenceReferences", []):
        # Object projections are for reauthorization and UI navigation. The
        # model can cite only observations and needs the per-query evidenceId.
        ref.pop("sourceObjects", None)
    if result["toolName"] == "get_topology_context" and view.get("data"):
        # A historical relation query joins current device rows. Never give
        # the model those present-day fields as evidence of a historical state.
        data = view["data"]
        data["nodes"] = [{"deviceId": node["deviceId"]} for node in data["nodes"]]
        for relation in data["relations"]:
            relation.pop("direction", None)
    return view


def query_summary(name, data, empty, sampled):
    if empty:
        if data["total"]:
            return "本页没有记录，其他页仍有匹配结果。"
        return "本次查询未匹配到记录，仅覆盖当时可见的范围。"
    if sampled:
        return "摄像机观测仅反映采样时刻的状态，无法证明录像完整。"
    return {
        "query_devices": "列表只核对对象与连接状态。取流、设备访问、采集是否中断需按 deviceId 查 get_device_detail。",
        "get_device_detail": "设备详情反映查询时的状态，需结合最近一次观测判断。",
        "get_device_status_history": "设备状态变化按历史记录核查，查询时间与状态变化时间可能不同。",
        "query_anomalies": "异常记录仅覆盖本次筛选范围，恢复时间请以异常详情为准。",
        "get_incident_detail": "故障详情反映查询时的处理进度和当时可见的证据。",
        "query_incidents": "故障列表仅覆盖本次筛选范围，处理进度可能已变化。",
        "get_topology_context": "拓扑按查询条件取值，节点状态取自查询时刻。",
        "query_work_orders": "工单列表反映查询时的处理进度，后续可能有新的维修记录。",
        "get_maintenance_history": "维修和验收记录仅覆盖本次查询范围。",
    }[name]


def visibility_hash(data):
    """Track the objects/counts actually disclosed, without requiring unchanged live heartbeat times."""

    def visible(value):
        if isinstance(value, dict):
            return {
                key: visible(item)
                for key, item in value.items()
                if key.endswith("Id")
                or (key in {"diagnosis", "evidenceIds", "unlinkedAt"} and item)
                or (key == "acceptanceRecords" and item)
                or key
                in {
                    "items",
                    "nodes",
                    "relations",
                    "anomalyLinks",
                    "deviceItems",
                    "total",
                    "completeness",
                    "unknownRelations",
                }
            }
        if isinstance(value, list):
            return [visible(item) for item in value]
        return value

    return fingerprint(visible(data))


def source_objects(data, arguments):
    """Business object IDs and versions accompany the query reference, never a fabricated source."""
    found = {}
    kinds = {
        "deviceId": "DEVICE",
        "sourceDeviceId": "DEVICE",
        "targetDeviceId": "DEVICE",
        "candidateRootDeviceId": "DEVICE",
        "ipcDeviceId": "DEVICE",
        "incidentId": "INCIDENT",
        "anomalyId": "ANOMALY",
        "workOrderId": "WORK_ORDER",
        "monitoringPointId": "MONITORING_POINT",
    }

    def visit(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in kinds and isinstance(item, str) and item:
                    found[(kinds[key], item)] = {
                        "sourceType": kinds[key],
                        "sourceId": item,
                        "sourceVersion": value.get("version"),
                        "stateVersion": value.get("stateVersion"),
                        "occurredAt": value.get(
                            "updatedAt", value.get("openedAt", value.get("createdAt"))
                        ),
                    }
                elif isinstance(item, (dict, list)):
                    visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(arguments)
    visit(data)
    return list(found.values())[:100]


class ToolRunner(BusinessQueries):
    _RECHECK_LIMIT = 4

    def __init__(self, settings, repository, *, gateway=None):
        super().__init__(settings)
        self.repository, self.gateway = repository, gateway
        # Shared across conversations, history reads and live responses. Never cache grants.
        self._recheck_slots = asyncio.Semaphore(self._RECHECK_LIMIT)

    async def fetch(self, name, raw_arguments, principal, business, correlation):
        if self.gateway is not None:
            return await self.gateway.fetch(name, raw_arguments, principal, correlation)
        # Direct transport is retained for isolated domain tests and the MCP server only.
        return await super().fetch(name, raw_arguments, principal, business, correlation)

    async def execute(self, name, raw_arguments, deps):
        if name not in CONTRACTS:
            raise ServiceError("TOOL_NOT_ALLOWED", 403, "工具未开放")
        try:
            validated = CONTRACTS[name][0].model_validate(raw_arguments)
            safe_arguments = validated.model_dump(mode="json", by_alias=True, exclude_none=True)
        except ValidationError:
            validated = None
            safe_arguments = {}  # Invalid caller payloads never enter persistent summaries or logs.
        call_id = await run_in_threadpool(
            self.repository.start_tool,
            deps.principal.user_id,
            deps.run_id,
            name,
            safe_arguments,
            self.settings.max_tool_calls,
        )
        await deps.emit("tool.started", {"toolCallId": call_id, "toolName": name})
        query_key = fingerprint({"name": name, "arguments": safe_arguments})
        repeated = query_key in deps.query_fingerprints
        deps.query_fingerprints.add(query_key)
        start, provenance, digest = time.monotonic(), None, None
        try:
            if (
                validated is not None and deps.inquiry is not None
                and query_key in deps.inquiry.forbidden
            ):
                # A denial is terminal for these arguments in this run. Do not
                # suppress other objects, fresh runs, or the citation recheck.
                raise ServiceError("QUERY_ALREADY_DENIED", 403, "本轮相同查询已被拒绝")
            if deps.inquiry is not None and query_key in deps.inquiry.completed:
                # No cached grant, response or fabricated evidence. The SDK and
                # repository still account for this tool call against their limits.
                deps.inquiry.duplicate = True
                raise ServiceError("QUERY_ALREADY_COMPLETED", 409, "本轮已完成相同查询")
            async with asyncio.timeout(self.settings.tool_timeout_seconds):
                data, completeness, freshness, cut, effective = await self.fetch(
                    name, raw_arguments, deps.principal, deps.business, deps.correlation_id
                )
            empty = "items" in data and not data["items"] and not cut
            evidence_id = str(uuid.uuid4())
            # Keep the original sampling time separate from the query time. A later
            # check of the caller's access must never refresh these historical values.
            observation = data.get("cameraObservation") or {}
            observed_at = (
                observation.get("checkedAt")
                if name == "get_device_detail"
                and data.get("managedSource") == "HIKVISION"
                and observation.get("monitoringStatus") == "RUNNING"
                else None
            )
            reference = s.EvidenceView(
                evidenceId=evidence_id,
                sourceContext=CONTRACTS[name][2],
                sourceId=call_id,
                retrievedAt=datetime.now(UTC).isoformat(),
                observedAt=observed_at,
                completeness=completeness,
                truncated=cut,
                sourceVersion=data.get("version"),
                freshnessStatus=freshness,
                summary=query_summary(name, data, empty, observed_at),
                sourceObjects=source_objects(data, effective),
            )
            reference.observations = deps.book.register(name, effective, data, reference)
            result = s.ToolResult[dict](
                toolName=name,
                status="EMPTY" if empty else "SUCCEEDED",
                data=data,
                evidenceReferences=[reference],
                completeness=completeness,
                freshnessStatus=freshness,
                truncated=cut,
            )
            provenance = {
                "tool": name,
                "arguments": effective,
                "authorizationVersion": deps.principal.authorization_version,
                "sourceObjects": reference.sourceObjects,
            }
            digest = visibility_hash(data)
            if deps.inquiry is not None:
                deps.inquiry.observe(query_key, name, effective, data, reference)
        except (ValidationError, ValueError):
            result = s.ToolResult(
                toolName=name,
                status="REJECTED",
                authorization="DENIED",
                errorCode="INVALID_ARGUMENT_OR_RESPONSE",
                safeMessage="参数或上游数据不符合工具契约，请核查后重试",
            )
        except (TimeoutError, ServiceError) as error:
            code = error.code if isinstance(error, ServiceError) else "TOOL_TIMEOUT"
            denied = isinstance(error, ServiceError) and error.status in {401, 403, 404}
            if (
                isinstance(error, ServiceError) and error.status == 403
                and validated is not None and deps.inquiry is not None
            ):
                deps.inquiry.forbidden.add(query_key)
            if isinstance(error, ServiceError) and error.status == 401:
                await run_in_threadpool(
                    self.repository.finish_tool,
                    deps.principal.user_id,
                    deps.run_id,
                    call_id,
                    s.ToolResult(
                        toolName=name, status="REJECTED", authorization="DENIED", errorCode=code
                    ),
                    None,
                    None,
                    round((time.monotonic() - start) * 1000),
                )
                raise
            result = s.ToolResult(
                toolName=name,
                status="REJECTED"
                if denied or code == "QUERY_ALREADY_COMPLETED"
                else "TIMED_OUT"
                if code in {"TOOL_TIMEOUT", "UPSTREAM_TIMEOUT"}
                else "FAILED",
                authorization="DENIED" if denied else "CURRENT_USER_SCOPE",
                errorCode=code,
                safeMessage=(
                    "本轮相同条件已查，请使用先前的本轮证据。"
                    if code == "QUERY_ALREADY_COMPLETED"
                    else "本轮访问已被拒绝，请停止重复查询并说明权限限制。"
                    if code == "QUERY_ALREADY_DENIED"
                    else "查询不可用或无权限，不能据此判断没有异常"
                ),
            )
        duration = round((time.monotonic() - start) * 1000)
        await run_in_threadpool(
            self.repository.finish_tool,
            deps.principal.user_id,
            deps.run_id,
            call_id,
            result,
            provenance,
            digest,
            duration,
        )
        for reference in result.evidenceReferences:
            deps.evidence_ids.add(reference.evidenceId)
        if (
            result.status in {"FAILED", "REJECTED", "TIMED_OUT"}
            and result.errorCode != "QUERY_ALREADY_COMPLETED"
        ):
            deps.incomplete = True
            if deps.inquiry is not None:
                deps.inquiry.last_tool = "failed"
                deps.inquiry.duplicate = False
            if result.errorCode == "INVALID_ARGUMENT_OR_RESPONSE":
                deps.book.conditions.add("INVALID_QUERY")
            elif result.authorization == "DENIED":
                deps.book.conditions.add("ACCESS")
            elif result.status == "TIMED_OUT":
                deps.book.conditions.add("TIMEOUT")
            else:
                deps.book.conditions.add("UNAVAILABLE")
        LOG.info(
            "tool_completed correlation=%s run=%s tool_call=%s name=%s status=%s latency_ms=%s repeated_query=%s",
            deps.correlation_id,
            deps.run_id,
            call_id,
            name,
            result.status,
            duration,
            repeated,
        )
        await deps.emit(
            "tool.completed",
            {
                "toolCallId": call_id,
                "toolName": name,
                "status": result.status,
                "durationMs": duration,
                "evidenceCount": len(result.evidenceReferences),
            },
        )
        return result.model_dump(mode="json")

    def tools(self):
        def create(name, contract):
            async def invoke(ctx, **arguments):
                if name == "query_devices" and ctx.deps.draft_requested and arguments.get("keyword"):
                    if arguments.get("assetStatus") is None:
                        arguments["assetStatus"] = "IN_SERVICE"
                result = await self.execute(name, arguments, ctx.deps)
                if ctx.deps.inquiry is not None and result["status"] in {"SUCCEEDED", "EMPTY"}:
                    result["investigationProgress"] = ctx.deps.inquiry.progress()
                    for ref in result["evidenceReferences"]:
                        ref["observationRefs"] = [
                            token for token, finding in ctx.deps.book.references.items()
                            if finding.evidenceId == ref["evidenceId"]
                        ]
                    return model_view(result, for_draft=ctx.deps.draft_requested)
                return result

            return Tool.from_schema(
                invoke,
                name=name,
                description=contract[3],
                json_schema=contract[0].model_json_schema(by_alias=True),
                takes_ctx=True,
                sequential=True,
            )

        return tuple(create(name, contract) for name, contract in CONTRACTS.items())

    async def revalidate(self, evidence, principal, business, correlation):
        status = await self.visibility_status(
            evidence, principal, business, correlation, resolve_links=False
        )
        return status == "VISIBLE"

    async def visibility_status(
        self, evidence, principal, business, correlation, *, resolve_links=True
    ):
        """Only VISIBLE permits disclosure. All other outcomes suppress the entire answer."""
        denied = "REDACTED_BY_CURRENT_AUTHORIZATION"
        if not evidence:
            return "NO_EVIDENCE"
        if len(evidence) > self.settings.max_tool_calls:
            return denied

        if any(
            item["authorizationVersion"] != principal.authorization_version
            or item["toolName"] not in CONTRACTS
            for item in evidence
        ):
            return denied

        # Resolve labels from the *newly authorized* response. They are display
        # metadata only, not persisted facts, route keys, or model instructions.
        current_names = {}
        linked_devices = set()

        def remember(row):
            identity, label = row.get("deviceId"), row.get("name")
            if (
                identity and isinstance(label, str) and label.isprintable()
                and 0 < len(label.strip()) <= 80 and label.strip() != identity
            ):
                current_names.setdefault(identity, set()).add(label.strip())

        async def check(item):
            try:
                async with asyncio.timeout(self.settings.tool_timeout_seconds), self._recheck_slots:
                    data, *_ = await self.fetch(
                        item["toolName"], item["arguments"], principal, business, correlation
                    )
                if visibility_hash(data) != item["resultHash"]:
                    return denied
                if item["toolName"] in {"get_device_detail", "query_devices"}:
                    for row in data.get("items", [data]):
                        remember(row)
                elif resolve_links and item["toolName"] in {
                    "get_incident_detail", "get_topology_context", "query_anomalies",
                    "get_device_status_history", "query_work_orders", "get_maintenance_history",
                }:
                    linked_devices.update(
                        obj["sourceId"] for obj in source_objects(data, {})
                        if obj["sourceType"] == "DEVICE"
                    )
                return "VISIBLE"
            except ServiceError as error:
                return "RECHECK_UNAVAILABLE" if error.status >= 500 or error.status == 429 else denied
            except (ValidationError, ValueError, TimeoutError):
                return "RECHECK_UNAVAILABLE"

        # Recheck independent read-only sources in bounded batches. A failed batch
        # suppresses the entire answer and no subsequent batch is submitted.
        for offset in range(0, len(evidence), self._RECHECK_LIMIT):
            batch = evidence[offset : offset + self._RECHECK_LIMIT]
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(check(item)) for item in batch]
            statuses = {task.result() for task in tasks}
            if denied in statuses:
                return denied
            if statuses != {"VISIBLE"}:
                return "RECHECK_UNAVAILABLE"

        # Incident and topology reads often carry IDs alone. Resolve only IDs
        # present in both the cited sources and fresh results, under this viewer.
        # Optional metadata has one bounded batch and may fail independently.
        async def resolve(identity):
            try:
                async with asyncio.timeout(self.settings.tool_timeout_seconds), self._recheck_slots:
                    row, *_ = await self.fetch(
                        "get_device_detail", {"deviceId": identity}, principal, business, correlation
                    )
                if row.get("deviceId") == identity:
                    remember(row)
            except (ServiceError, ValidationError, ValueError, TimeoutError):
                return

        missing = dict.fromkeys(
            obj["sourceId"] for ref in evidence for obj in ref.get("sourceObjects", [])
            if obj.get("sourceType") == "DEVICE" and obj.get("sourceId") in linked_devices
            and obj["sourceId"] not in current_names
        )
        async with asyncio.TaskGroup() as group:
            for identity in list(missing)[:self._RECHECK_LIMIT]:
                group.create_task(resolve(identity))
        for ref in evidence:
            if "sourceObjects" not in ref:
                continue
            sources = []
            for obj in ref["sourceObjects"]:
                source = {k: v for k, v in obj.items() if k != "currentName"}
                labels = current_names.get(source.get("sourceId"))
                if source.get("sourceType") == "DEVICE" and labels and len(labels) == 1:
                    source["currentName"] = next(iter(labels))
                sources.append(source)
            ref["sourceObjects"] = sources
        return "VISIBLE"
