"""Typed, run-local support for model selections. No model prose enters a finding.

An evidence ID identifies a whole query (often a page). The remaining coordinates
identify one authorised observation in it. Query snapshots, event times and camera
samples deliberately have different meanings even when their timestamps coincide.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.tool_schemas import Observation, camera_sample_issue


class Finding(Observation):
    evidenceId: str = Field(min_length=1, max_length=64)


class Investigation(BaseModel):
    """Select only observations returned by this run and the documented action/gap codes."""

    model_config = ConfigDict(extra="forbid")
    findings: list[Finding] = Field(max_length=12)
    actions: list[str] = Field(max_length=5)
    gaps: list[str] = Field(max_length=5)


class Selection(BaseModel):
    """Select current observations by their short reference or exact coordinates."""

    model_config = ConfigDict(extra="forbid")
    findings: list[str | Finding] = Field(
        max_length=12, description="优先填写本轮 observationRefs 中的短编号字符串，按回答顺序选择。"
    )
    actions: list[str] = Field(max_length=5)
    gaps: list[str] = Field(max_length=5)


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement: str = Field(min_length=1, max_length=2000)
    evidenceIds: list[str] = Field(min_length=1, max_length=20)


class Answer(BaseModel):
    """Stable public contract, including for older persisted messages."""

    model_config = ConfigDict(extra="forbid")
    facts: list[Claim] = Field(max_length=20)
    inferences: list[Claim] = Field(max_length=20)
    recommendations: list[str] = Field(max_length=20)
    unknowns: list[str] = Field(max_length=20)


ACTIONS = {
    "VERIFY_ACCESS": "请核对当前账号权限或设备访问凭据，请勿在会话中发送密码。",
    "CHECK_STREAM": "请分别核查设备访问和媒体通路，等待下一次有效取流观测。",
    "CHECK_PLAYER": "请核对浏览器播放错误和预览服务的首帧记录。",
    "CHECK_RECORDING": "请在录像端核对通道、写入记录并抽查对应时段的回放。",
    "CHECK_MONITORING": "请核对采集进程、设备时钟和平台最近收件时间。",
    "CHECK_HISTORY": "请按事发时间核对连接变化与异常记录。",
    "REVIEW_TOPOLOGY": "请按事发时的网络关系核对上联端口，供电依赖需单独排查。",
    "CHECK_HANDLING": "请主管核对关联故障、派修和验收记录后再决定下一步。",
    "CONFIRM_DEVICE": "请补充设备编号或具体位置以确认查询对象。",
    "RETRY": "请稍后重新查询，并核对最新的业务记录。",
    "REVIEW_DRAFT": "维修工单草稿已生成，尚未正式派修。请核对设备、内容和版本后再确认。",
}
GAPS = {
    "ACCESS": "当前无法访问所需来源，不能据此断言没有记录。",
    "TIMEOUT": "查询超时，暂时无法给出该项结论。",
    "INVALID_QUERY": "查询条件或返回数据未通过校验，无法据此判断。",
    "UNAVAILABLE": "部分查询暂时不可用，无法据此判断是否有记录。",
    "MONITORING": "缺少有效的监测证据，无法判断设备是否发生物理故障。",
    "VIDEO": "尚不能确认对应时刻的视频取流结果。",
    "PLAYBACK": "设备侧采样无法证明浏览器能够播放。",
    "RECORDING": "没有录像写入、完整性或回放的直接证据。",
    "ROOT": "现场根因仍需结合业务确认记录核实。",
    "HISTORY": "当前观测不能还原事发时的状态。",
    "CLARIFY_TIME": "请指定要核查的事件时刻，或说明对应的是哪一次变化。",
    "HANDLING": "设备恢复不能代替派修决定或维修验收。",
    "PARTIAL": "查询只覆盖部分记录，无法据此排除其他结果。",
    "AMBIGUOUS": "有多台设备符合条件，请指定要查的设备编号。",
    "CONFLICT": "来源之间存在冲突，暂不采用有争议的状态。",
    "MISSING": "现有证据不足以支持进一步结论。",
    "DRAFT": "草稿没有通过业务校验，请核对当前处置阶段和权限。",
}

QUERY_LABELS = {
    "query_devices": ("设备", None),
    "get_device_status_history": ("状态变化", "平台收件时间"),
    "query_anomalies": ("异常", "末次观测时间"),
    "query_incidents": ("故障", "故障开启时间"),
    "query_work_orders": ("工单", "工单创建时间"),
    "get_maintenance_history": ("维修工单", "工单创建时间"),
}


def query_scope(tool, args):
    label, clock = QUERY_LABELS[tool]
    scope = "、".join(
        f"{title} {args[key]}"
        for key, title in (("deviceId", "设备"), ("incidentId", "故障"), ("workOrderId", "工单"))
        if args.get(key)
    )
    if clock and args.get("from") and args.get("to"):
        scope += f"（按{clock} {utc(args['from'])} 至 {utc(args['to'])}，不含结束时刻）"
    return f"{scope} 的{label}" if scope else label

CONNECTIVITY = {"ONLINE": "在线", "OFFLINE": "离线", "UNKNOWN": "未知"}
ANOMALY_LABELS = {
    "DEVICE_CONNECTION_LOST": "失联",
    "CAMERA_NO_VIDEO": "无视频信号",
    "CAMERA_STREAM_UNAVAILABLE": "取流失败",
    "SWITCH_DEVICE_ERROR": "交换机异常",
    "SWITCH_PORT_LINK_DOWN": "交换机端口断链",
    "SWITCH_POE_FAULT": "交换机供电异常",
    "NVR_RECORDING_STOPPED": "录像停止",
}
ACCESS = {
    "AVAILABLE": "可访问",
    "UNREACHABLE": "不可达",
    "AUTH_FAILED": "鉴权失败",
    "ERROR": "访问出错",
    "VERIFYING": "仍在核验",
    "UNKNOWN": "未知",
}
STREAM = {
    "AVAILABLE": "采样时收到视频 RTP 数据，不代表录像或网页播放正常",
    "UNAVAILABLE": "取流不可用",
    "AUTH_FAILED": "取流鉴权失败",
    "ERROR": "取流出错",
    "NOT_CHECKED": "本轮未检查视频",
    "VERIFYING": "取流仍在核验，尚不能确认恢复",
    "UNKNOWN": "取流状态未知",
}
ORDER = {
    "OPEN": "待分派",
    "ASSIGNED": "已派发",
    "ACCEPTED": "已接单",
    "IN_PROGRESS": "处理中",
    "VERIFYING": "待验收",
    "RETURNED": "已退回",
    "CLOSED": "已关闭",
    "CANCELLED": "已取消",
}
INCIDENT = {
    "PENDING_REVIEW": "待研判",
    "OPEN": "待处理",
    "PROCESSING": "处理中",
    "PENDING_CLOSE": "待关闭",
    "CLOSED": "已关闭",
    "REJECTED": "已否决",
}


def utc(value):
    if not value:
        return None
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        return None
    return stamp.astimezone(UTC).isoformat().replace("+00:00", "Z")


def camera_fields(row, queried, emit):
    device = row["deviceId"]
    observation = row.get("cameraObservation")
    if not observation or not (at := utc(observation["checkedAt"])):
        return
    running = observation["monitoringStatus"] == "RUNNING"
    description = f"设备 {device} 监测运行中，采样时间 {at}。"
    if not running:
        issue = (
            camera_sample_issue(datetime.fromisoformat(at), datetime.fromisoformat(queried))
            if queried
            else None
        )
        if issue == "FUTURE":
            description = (
                f"设备 {device} 的采样时间 {at} 晚于查询时间，请核对设备时钟，暂不采用该样本。"
            )
        elif issue == "EXPIRED":
            description = f"设备 {device} 监测已中断，末次采样 {at} 已过期，不能据此判断设备离线。"
        else:
            description = f"设备 {device} 监测已中断，采样时间 {at}，不能据此判断设备离线。"
    emit("MONITORING", device, observation["monitoringStatus"], description, at)
    if not running:
        return
    access, stream = observation["deviceAccess"], observation["streamStatus"]
    emit("ACCESS", device, access, f"{at} 设备 {device} 访问探测结果为{ACCESS[access]}。", at)
    if access == "AVAILABLE" or stream in {"NOT_CHECKED", "UNKNOWN"}:
        emit("STREAM", device, stream, f"{at} 设备 {device} 的视频观测结果为{STREAM[stream]}。", at)


def topology_fields(data, args, complete, emit):
    at = utc(data["asOf"])
    if not at or (args.get("asOf") and utc(args["asOf"]) != at):
        return
    nodes = {node["deviceId"] for node in data["nodes"]}
    edges = defaultdict(set)
    parents = defaultdict(set)
    visible_edges = []
    for row in data["relations"]:
        source, target = row["sourceDeviceId"], row["targetDeviceId"]
        if source == target or source not in nodes or target not in nodes:
            continue
        start, end = utc(row.get("validFrom")), utc(row.get("validTo"))
        if (
            row.get("validFrom")
            and (not start or datetime.fromisoformat(start) > datetime.fromisoformat(at))
        ) or (
            row.get("validTo")
            and (not end or datetime.fromisoformat(end) <= datetime.fromisoformat(at))
        ):
            continue
        kind = row["relationType"]
        if kind == "NETWORK":
            edges[source].add(target)
            parents[target].add(source)
        visible_edges.append((kind, source, target))
    if complete and not data["unknownRelations"]:
        for source, children in edges.items():
            members = ",".join(sorted(children))
            if (
                2 <= len(children)
                and len(members) <= 500
                and all(len(parents[c]) == 1 for c in children)
            ):
                emit(
                    "COMMON_UPSTREAM",
                    source,
                    members,
                    f"{at}，{members} 的共同网络上联为 {source}。这条关联可以用于排查，尚不足以判定根因。",
                    at,
                    inference=True,
                )
    for kind, source, target in visible_edges:
        label = {"NETWORK": "网络上联", "POWER": "供电上游", "VIDEO": "录像关联设备"}[kind]
        emit(kind, target, source, f"{at} 设备 {target} 的{label}为 {source}。", at)


DIAGNOSIS = {
    "UPSTREAM": "优先核对上联设备和下联受影响范围",
    "DEVICE": "先核对单台设备的接入与供电",
    "STREAM": "先核对取流鉴权与媒体通路",
    "RECORDING": "先核对录像通道和写入记录",
    "INSUFFICIENT": "证据不足，暂时无法确定排查方向",
    "RECOVERED": "关联观测已恢复，仍需另查处置和验收记录",
}


def incident_fields(row, emit):
    identity, status = row["incidentId"], row["status"]
    number = row.get("incidentNo") or identity
    label = f"故障 {number}"
    if status in INCIDENT:
        emit(
            "INCIDENT",
            identity,
            status,
            f"{label} 目前{INCIDENT[status]}。",
            version=row["version"],
        )
    if (
        status == "NO_DISPATCH"
        and row.get("noDispatchReason")
        and (at := utc(row.get("noDispatchAt")))
    ):
        emit(
            "DISPOSITION",
            identity,
            status,
            f"{label} 于 {at} 已记录本次无需派修，设备是否恢复需另查。",
            at,
        )
    root = row["rootCauseStatus"]
    if root == "CONFIRMED" and (text := (row.get("confirmedRootCauseText") or "").strip()):
        emit(
            "ROOT_CAUSE",
            identity,
            root,
            f"{label} 的根因已确认，记录为“{text}”。",
            version=row["version"],
        )
    elif root in {"UNKNOWN", "UNCONFIRMED", "CANDIDATE"}:
        candidate = row.get("candidateRootDeviceId")
        note = f"当前的排查线索指向 {candidate}。" if candidate else ""
        emit(
            "ROOT_CAUSE",
            identity,
            root,
            f"{label} 的根因尚未确认。{note}",
            version=row["version"],
        )
    linked = sorted(
        {
            item["deviceId"]
            for item in row.get("anomalyLinks", [])
            if item.get("deviceId") and not item.get("unlinkedAt")
        }
    )
    members = ",".join(linked)
    if members and len(members) <= 500:
        emit(
            "LINKED_DEVICES",
            identity,
            members,
            f"{label} 关联的设备包括 {'、'.join(linked)}。",
            version=row["version"],
        )
    if advice := row.get("diagnosis"):
        direction = advice["kind"]
        target = advice.get("priorityDeviceId")
        at = utc(advice.get("observedAt"))
        if at and advice.get("evidenceIds") and (not target or target in linked):
            note = f"（优先设备 {target}）" if target else ""
            emit(
                "DIAGNOSIS", identity, direction,
                f"根据{label} 截至 {at} 的观测，{DIAGNOSIS[direction]}{note}。"
                "这是当时的排查线索，根因以人工确认记录为准。",
                at, inference=True, version=row["version"],
            )


def order_fields(row, emit):
    identity, status = row["workOrderId"], row["status"]
    number = row.get("workOrderNo") or identity
    if status in ORDER:
        origin = "手工" if row["sourceType"] == "MANUAL" else ""
        emit(
            "ORDER",
            identity,
            status,
            f"{origin}工单 {number} 目前{ORDER[status]}。",
            version=row["version"],
        )
    if row["sourceType"] == "INCIDENT" and (incident := row.get("incidentId")):
        if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", incident):
            emit(
                "ORDER_INCIDENT", identity, incident,
                f"工单 {number} 关联故障 {incident}。", version=row["version"],
            )
    for record in row.get("repairRecords", []):
        kind = record["recordType"]
        label = {"DIAGNOSIS": "诊断", "ACTION": "维修操作", "RESULT": "维修结果", "NOTE": "备注"}
        if kind in label and (at := utc(record.get("recordedAt"))):
            emit("REPAIR", identity, kind, f"工单 {number} 于 {at} 新增了{label[kind]}记录。", at)
    for record in row.get("acceptanceRecords", []):
        result, at = record["result"], utc(record.get("acceptedAt"))
        if not at:
            continue
        if result == "PASS" and status == "CLOSED":
            emit("ACCEPTANCE", identity, result, f"工单 {number} 于 {at} 验收通过。", at)
        elif result in {"RETURN", "REJECT", "RETURNED"}:
            emit("ACCEPTANCE", identity, result, f"工单 {number} 于 {at} 验收退回。", at)


@dataclass
class EvidenceBook:
    """Maps exact source coordinates to server-rendered, authorized observations."""

    entries: dict = field(default_factory=dict)
    references: dict[str, Finding] = field(default_factory=dict)
    values: dict = field(default_factory=lambda: defaultdict(set))
    conditions: set[str] = field(default_factory=set)
    device_targets: dict[str, set[str]] = field(default_factory=dict)
    incident_targets: dict[str, str] = field(default_factory=dict)
    draft_ready: bool = False
    selection: list[dict] = field(default_factory=list)
    complete_topologies: set[str] = field(default_factory=set)
    ambiguous_lists: set[str] = field(default_factory=set)

    def resolve(self, selection: Selection) -> Investigation | None:
        findings = []
        for item in selection.findings:
            if isinstance(item, str):
                if item not in self.references:
                    return None
                item = self.references[item]
            findings.append(item)
        return Investigation(findings=findings, actions=selection.actions, gaps=selection.gaps)

    def guidance(self):
        """Summarize actionable blockers without forwarding any record text as instructions."""
        notes = {
            "AMBIGUOUS": "多设备匹配。单数且未定位时用 DEVICE_MATCH 列出候选，不能擅自选择或拟单。",
            "PARTIAL": "只查到部分结果。若需要完整范围，缩小筛选或查后续页。",
            "CONFLICT": "同一时刻或版本出现冲突，保留独立结论，冲突项另查。",
            "INVALID_QUERY": "检查参数与目标，不能把校验失败说成无权限。",
            "UNAVAILABLE": "查询服务暂不可用，不代表没有业务记录。",
            "ACCESS": "当前授权下不可核查，不得改用其他身份。",
            "TIMEOUT": "调用超时，不重复调用相同查询。",
            "DRAFT": "草稿未通过校验，不宣称已派修。",
        }
        return " ".join(f"{code}：{text}" for code, text in notes.items() if code in self.conditions)

    def register(self, tool, args, data, reference):
        observed = []
        queried = utc(reference.retrievedAt)
        complete = reference.completeness == "COMPLETE" and not reference.truncated

        def emit(kind, subject, value, text, at=None, *, version=None, inference=False):
            stamp = at or queried
            if not stamp or not subject or len(subject) > 64:
                return
            key = Finding(
                kind=kind, subjectId=subject, value=value, at=stamp, evidenceId=reference.evidenceId
            )
            # Page counts from different filters can legitimately differ at the same instant.
            slots = [] if kind in {"PAGE", "RESULT_COUNT", "REPAIR"} else [(kind, subject, stamp)]
            if version:
                slots.append((kind, subject, version))
            for slot in slots:
                self.values[slot].add(value)
                if len(self.values[slot]) > 1:
                    self.conditions.add("CONFLICT")
            # Enforce the bound on what the model may cite, even with a long history.
            if len(observed) < 48:
                self.entries[key] = (text, inference, slots)
                # Namespaced by the query, never by a position in prior dialogue.
                token = f"{kind}_{reference.evidenceId[:8]}_{len(observed) + 1}"
                if token in self.references and self.references[token] != key:
                    token = f"{kind}_{reference.evidenceId}_{len(observed) + 1}"
                self.references[token] = key
                observed.append(Observation(kind=kind, subjectId=subject, value=value, at=stamp))
            else:
                self.conditions.add("PARTIAL")
                reference.observationsTruncated = True

        if not complete:
            self.conditions.add("PARTIAL")
        targets = set()
        if tool == "get_device_detail":
            targets = {data["deviceId"]}
        if tool == "get_incident_detail" and data["status"] in {"OPEN", "PROCESSING"}:
            self.incident_targets[reference.evidenceId] = data["incidentId"]
            targets = {
                row["deviceId"]
                for row in data["anomalyLinks"]
                if row.get("deviceId") and not row.get("unlinkedAt")
            }
        self.device_targets[reference.evidenceId] = targets
        if "items" in data:
            label = query_scope(tool, args)
            if tool == "query_devices" and args.get("keyword") and data["total"] > 1:
                self.conditions.add("AMBIGUOUS")
                self.ambiguous_lists.add(reference.evidenceId)
            if not data["items"] and not data["total"] and complete:
                emit("RESULT_COUNT", tool, "0", f"{label}：当前可见范围内没有匹配记录。")
            elif data["total"] > len(data["items"]):
                size, total = len(data["items"]), data["total"]
                emit(
                    "PAGE",
                    tool,
                    f"{size}/{total}",
                    f"{label}：共有 {total} 条可见记录符合筛选条件，本页返回 {size} 条。",
                )
        if tool == "get_topology_context":
            if complete and not data["unknownRelations"]:
                self.complete_topologies.add(reference.evidenceId)
            topology_fields(data, args, complete, emit)
        for row in data.get("items", [data]):
            if tool in {"get_device_detail", "query_devices"}:
                identity, state = row["deviceId"], row["connectivityStatus"]
                interrupted = row.get("managedSource") == "HIKVISION" and (
                    row.get("dataFreshness") == "STALE"
                    or (
                        tool == "get_device_detail"
                        and (row.get("cameraObservation") or {}).get("monitoringStatus")
                        != "RUNNING"
                    )
                )
                if state in CONNECTIVITY and not (interrupted and state != "UNKNOWN"):
                    emit(
                        "CONNECTIVITY",
                        identity,
                        state,
                        f"查询时设备 {identity} 的连接状态为{CONNECTIVITY[state]}。",
                        version=row.get("stateVersion"),
                    )
                if tool == "get_device_detail" and row.get("managedSource") == "HIKVISION":
                    camera_fields(row, queried, emit)
                if tool == "query_devices":
                    name = (row.get("name") or row.get("assetCode") or "").strip()
                    title = f"「{name}」" if name and name.isprintable() and len(name) <= 80 else ""
                    emit(
                        "DEVICE_MATCH", identity, identity,
                        f"匹配到设备{title}（{identity}）。",
                    )
            elif tool == "get_device_status_history":
                before, after = row.get("oldValue"), row["newValue"]
                stamp = utc(row.get("occurredAt"))
                received = utc(row.get("receivedAt"))
                if args.get("from") and args.get("to") and (
                    not received or not datetime.fromisoformat(args["from"])
                    <= datetime.fromisoformat(received) < datetime.fromisoformat(args["to"])
                ):
                    self.conditions.add("PARTIAL")
                    complete = False
                    continue
                if (
                    row["stateDimension"] == "CONNECTIVITY"
                    and stamp
                    and before in CONNECTIVITY
                    and after in CONNECTIVITY
                ):
                    extra = f"平台收件时间为 {received}。" if received and received != stamp else ""
                    emit(
                        "CONNECTIVITY_CHANGE",
                        args["deviceId"],
                        f"{before}>{after}",
                        f"{stamp} 设备 {args['deviceId']} 由{CONNECTIVITY[before]}变为{CONNECTIVITY[after]}。{extra}",
                        stamp,
                    )
            elif tool == "query_anomalies":
                state, identity = row["status"], row["anomalyId"]
                device, kind = row.get("deviceId"), row.get("anomalyType")
                first = utc(row.get("firstObservedAt"))
                if device and kind in ANOMALY_LABELS and first:
                    emit(
                        "ANOMALY_FIRST", identity, kind,
                        f"平台于 {first} 首次观测到设备 {device} 出现「{ANOMALY_LABELS[kind]}」。",
                        first,
                    )
                if state == "RECOVERED" and (at := utc(row.get("recoveredAt"))):
                    subject = (
                        f"设备 {device} 的「{ANOMALY_LABELS[kind]}」告警"
                        if device and kind in ANOMALY_LABELS else f"异常 {identity} "
                    )
                    emit("ANOMALY", identity, state, f"{subject}于 {at} 恢复。", at)
                elif state == "ACTIVE":
                    emit(
                        "ANOMALY",
                        identity,
                        state,
                        f"查询时异常 {identity} 仍处于活动状态。",
                        version=row["version"],
                    )
            elif tool in {"get_incident_detail", "query_incidents"}:
                incident_fields(row, emit)
            elif tool in {"query_work_orders", "get_maintenance_history"}:
                order_fields(row, emit)
        if "items" in data and complete and data["items"] and data["total"] == len(data["items"]):
            emit(
                "RESULT_COUNT", tool, str(data["total"]),
                f"{label}：当前可见范围内有 {data['total']} 条匹配记录。",
            )
        return observed

    def covers_draft(self, draft):
        ids = draft.evidenceReferenceIds
        if not ids or any(key not in self.device_targets for key in ids):
            return False
        if draft.incidentId:
            # Do not borrow an unrelated incident's devices, nor substitute a
            # device listing for the selected incident's current membership.
            ids = [key for key in ids if self.incident_targets.get(key) == draft.incidentId]
        else:
            ids = [key for key in ids if key not in self.incident_targets]
        covered = set().union(*(self.device_targets[key] for key in ids))
        return all(item.deviceId in covered for item in draft.deviceItems)

    def review_plan(self, draft):
        """Select cited details for the persisted targets only, never model-authored prose."""
        findings = []
        for source in draft.evidenceReferenceIds:
            if draft.incidentId:
                if self.incident_targets.get(source) != draft.incidentId:
                    continue
                subjects = {draft.incidentId}
                kinds = ("INCIDENT",)
            else:
                if source in self.incident_targets:
                    continue
                subjects = self.device_targets[source] & {item.deviceId for item in draft.deviceItems}
                kinds = ("CONNECTIVITY", "MONITORING")
            for key in self.entries:
                if (
                    key.evidenceId == source and key.subjectId in subjects and key.kind in kinds
                    and all(len(self.values[slot]) == 1 for slot in self.entries[key][2])
                    and not any(item.subjectId == key.subjectId for item in findings)
                ):
                    findings.append(key)
                    break
            if len(findings) == 12:
                break
        gaps = [] if findings else ["CONFLICT" if "CONFLICT" in self.conditions else "MISSING"]
        return Investigation(findings=findings, actions=["REVIEW_DRAFT"], gaps=gaps)

    def reject_reason(self, plan):
        if not plan.findings and not plan.gaps:
            return "请选择有依据的事实，无法核实时必须说明缺少什么。"
        for key in plan.findings:
            if key not in self.entries:
                return "引用与对象、时刻、字段或取值不匹配。请复制本轮 observations 中的完整条目或说明未知。"
            if any(len(self.values[slot]) > 1 for slot in self.entries[key][2]):
                return "同一时刻或版本的证据冲突，请重新核查或使用 CONFLICT。"
            if key.kind == "COMMON_UPSTREAM" and any(
                self.values["NETWORK", child, key.at] != {key.subjectId}
                for child in key.value.split(",")
            ):
                return "设备存在相互冲突的上联记录，请核查拓扑。"
        if any(code not in ACTIONS for code in plan.actions):
            return "只能选择查询和人工核查建议，不可替主管作出处置决定。"
        if "REVIEW_DRAFT" in plan.actions and not self.draft_ready:
            return "没有本轮成功生成的待审阅草稿。"
        for code in plan.gaps:
            if code not in GAPS or (
                code in {
                    "ACCESS", "TIMEOUT", "PARTIAL", "AMBIGUOUS", "CONFLICT", "DRAFT",
                    "INVALID_QUERY", "UNAVAILABLE",
                }
                and code not in self.conditions
            ):
                return "未取得对应的限制记录，请核实原因或使用 MISSING。"
        return None

    def shared_links(self, findings):
        """Join only selected network edges known to be valid at one instant."""
        groups = defaultdict(dict)
        for key in findings:
            if key.kind == "NETWORK" and key.evidenceId in self.complete_topologies:
                groups[(key.at, key.value)][key.subjectId] = key.evidenceId
        for (at, source), targets in groups.items():
            if len(targets) < 2 or any(
                key.kind == "COMMON_UPSTREAM" and key.at == at and key.subjectId == source
                for key in findings
            ):
                continue
            members = "、".join(targets)
            yield Claim(
                statement=f"{at}，{members} 的共同网络上联为 {source}。仅凭上联关系无法确认根因。",
                evidenceIds=list(dict.fromkeys(targets.values())),
            )

    def render(self, plan):
        facts, inferences = [], []
        self.selection.clear()
        # The UI displays facts before inferences. Preserve that order when a
        # later question refers to "the second one", even across a page.
        selected = list(dict.fromkeys(plan.findings))
        if "AMBIGUOUS" in plan.gaps and not selected and len(self.ambiguous_lists) == 1:
            selected = [
                key for key in self.entries
                if key.kind == "DEVICE_MATCH" and key.evidenceId in self.ambiguous_lists
            ][:5]
        for key in sorted(selected, key=lambda k: self.entries[k][1]):
            text, inference, _ = self.entries[key]
            target = inferences if inference else facts
            target.append(Claim(statement=text, evidenceIds=[key.evidenceId]))
            self.selection.append({
                "evidenceId": key.evidenceId,
                "subjectId": key.subjectId,
                "kind": key.kind,
                "at": key.at,
                "position": len(self.selection),
            })
        inferences.extend(self.shared_links(selected))
        # A gap has no subject or time coordinate. It cannot negate a finding
        # about a specific device. Bound it to the unverified part of the query.
        gaps = dict(GAPS)
        for key in plan.findings:
            if key.kind == "STREAM" and key.value not in {"UNKNOWN", "VERIFYING", "NOT_CHECKED"}:
                gaps["VIDEO"] = "取流结论只适用于列出的设备和采样时刻，其他范围尚未核实。"
            elif key.kind == "MONITORING" and key.value == "RUNNING":
                gaps["MONITORING"] = "监测运行状态只反映对应采样时刻，无法证明期间一直正常。"
            elif key.kind == "ROOT_CAUSE" and key.value == "CONFIRMED":
                gaps["ROOT"] = "已确认的根因只适用于对应故障，其他故障需单独核实。"
        missing = list(dict.fromkeys(plan.gaps))
        for code in ("ACCESS", "TIMEOUT", "INVALID_QUERY", "UNAVAILABLE", "DRAFT"):
            if code in self.conditions and code not in missing:
                missing.append(code)
        if len(missing) > 1 and "MISSING" in missing:
            missing.remove("MISSING")
        actions = list(dict.fromkeys(plan.actions))
        if self.draft_ready and "REVIEW_DRAFT" not in actions:
            actions.insert(0, "REVIEW_DRAFT")
        if "AMBIGUOUS" in missing and "CONFIRM_DEVICE" in actions:
            actions.remove("CONFIRM_DEVICE")
        return Answer(
            facts=facts,
            inferences=inferences,
            recommendations=[ACTIONS[code] for code in actions],
            unknowns=[gaps[code] for code in missing],
        )
