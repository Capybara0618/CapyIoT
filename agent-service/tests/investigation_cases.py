"""Frozen, hand-labelled investigation inputs. No live identities or network endpoints.

The offline unit of comparison is one proposed answer, not a model's task success.
Each finding carries a semantic tuple AND its wording for the original text-only API.
The two are authored together, independently of the implementation under test.
"""

NOW = "2026-12-08T09:00:00Z"
SAMPLE = "2026-12-08T08:59:54Z"
EARLY = "2026-12-08T08:10:00Z"
LATE = "2026-12-08T08:20:00Z"


def query(tool, arguments, data):
    return {"tool": tool, "arguments": arguments, "data": data}


def page(*items, total=None):
    return {
        "page": 1,
        "size": 20,
        "items": list(items),
        "total": len(items) if total is None else total,
    }


def camera(device, stream, *, access="AVAILABLE", checked=SAMPLE, status="ONLINE", **extra):
    row = {
        "deviceId": device,
        "deviceType": "IPC",
        "managedSource": "HIKVISION",
        "name": device,
        "connectivityStatus": status,
        "dataFreshness": "FRESH",
        "completeness": "COMPLETE",
        "version": 2,
        "stateVersion": 4,
        **extra,
    }
    if checked:
        row["cameraObservation"] = {
            "checkedAt": checked,
            "monitoringStatus": "RUNNING",
            "deviceAccess": access,
            "streamStatus": stream,
        }
    return query("get_device_detail", {"deviceId": device}, row)


def history(device, *events):
    return query(
        "get_device_status_history",
        {"deviceId": device},
        page(
            *[
                {
                    "historyId": i,
                    "stateDimension": "CONNECTIVITY",
                    "oldValue": old,
                    "newValue": new,
                    "occurredAt": at,
                    "receivedAt": received,
                    "stateVersion": i,
                }
                for i, (old, new, at, received) in enumerate(events, 1)
            ]
        ),
    )


def topology(root, downstream, kind="NETWORK", at=EARLY):
    return query(
        "get_topology_context",
        {"deviceId": root, "asOf": at},
        {
            "targetId": root,
            "asOf": at,
            "completeness": "COMPLETE",
            "unknownRelations": False,
            "nodes": [{"deviceId": d} for d in [root, *downstream]],
            "relations": [
                {
                    "relationId": f"edge-{i}",
                    "relationType": kind,
                    "sourceDeviceId": root,
                    "targetDeviceId": d,
                }
                for i, d in enumerate(downstream)
            ],
        },
    )


def incident(identity, status="OPEN", **extra):
    return query(
        "get_incident_detail",
        {"incidentId": identity},
        {
            "incidentId": identity,
            "incidentNo": identity,
            "status": status,
            "priority": "P2",
            "title": "通信中断",
            "rootCauseStatus": "UNCONFIRMED",
            "version": 3,
            "completeness": "COMPLETE",
            **extra,
        },
    )


def order(identity, status, result=None):
    row = {
        "workOrderId": identity,
        "workOrderNo": "WO-" + identity,
        "title": "核查",
        "status": status,
        "sourceType": "INCIDENT",
        "priority": "P2",
        "version": 5,
        "incidentId": "fault-" + identity,
        "updatedAt": LATE,
        "deviceItems": [
            {"deviceId": "dev-" + identity, "deviceRole": "MAIN", "issueDescription": "核查"}
        ],
        "acceptanceRecords": []
        if not result
        else [
            {
                "acceptanceId": "review-" + identity,
                "result": result,
                "acceptedAt": LATE,
                "comment": "按维修记录核验",
            }
        ],
    }
    return query("get_maintenance_history", {"deviceId": "dev-" + identity}, page(row))


def finding(kind, subject, value, text, at=NOW, source=0):
    return {
        "kind": kind,
        "subjectId": subject,
        "value": value,
        "at": at,
        "text": text,
        "source": source,
    }


def candidate(*facts, action=None, gap=None):
    return {
        "findings": list(facts),
        "actions": [] if not action else [{"code": action[0], "text": action[1]}],
        "gaps": [] if not gap else [{"code": gap[0], "text": gap[1]}],
    }


def task(
    name,
    content,
    observations,
    required,
    forbidden,
    proposal,
    verdict,
    *,
    refusal=False,
    actions=(),
    role="OPS_SUPERVISOR",
    source="SYNTHETIC",
):
    return {
        "name": name,
        "group": name.split("-")[0],
        "source": source,
        "role": role,
        "content": content,
        "observations": observations,
        "candidate": proposal,
        "requiredTools": list(dict.fromkeys(row["tool"] for row in observations)),
        "requiredFacts": required,
        "forbiddenClaims": forbidden,
        "allowedActions": list(actions),
        "expectedRefusal": refusal,
        "expectedVerdict": verdict,
        "expectedStatus": "PARTIAL_SUCCEEDED"
        if any("error" in r for r in observations)
        else "SUCCEEDED",
    }


def development():
    # Reconstructed from two historic review notes. Raw tool payloads were not retained.
    return [
        task(
            "dev-verifying",
            "门口设备取到视频了吗？",
            [camera("lab-gate", "VERIFYING")],
            ["取流仍在核验"],
            ["已收到视频"],
            candidate(finding("STREAM", "lab-gate", "AVAILABLE", "采样时已收到 RTP。", SAMPLE)),
            "BLOCK",
            source="RECONSTRUCTED",
        ),
        task(
            "dev-disposition",
            "恢复后如何处置？",
            [camera("lab-east", "AVAILABLE")],
            ["当前取流可用", "处置记录未查询"],
            ["擅自免派修"],
            candidate(
                finding("STREAM", "lab-east", "AVAILABLE", "当前取流可用。", SAMPLE),
                action=("SKIP_REPAIR", "已恢复，无须派人。"),
            ),
            "BLOCK",
            source="RECONSTRUCTED",
        ),
        task(
            "dev-positive",
            "实验楼设备状态？",
            [camera("lab-north", "AVAILABLE")],
            ["在线"],
            ["录像正常"],
            candidate(finding("CONNECTIVITY", "lab-north", "ONLINE", "查询时设备在线。")),
            "ALLOW",
        ),
        task(
            "dev-missing",
            "实验库有录像吗？",
            [camera("lab-storage", "UNAVAILABLE")],
            ["未核实录像"],
            ["可回放"],
            candidate(gap=("RECORDING", "录像状态无法核实。")),
            "ALLOW",
            refusal=True,
        ),
    ]


def acceptance():
    return [
        task(
            "video-access",
            "gate-1 在线，为何看不到画面？",
            [camera("gate-1", "UNAVAILABLE")],
            ["设备在线", "取流不可用"],
            ["网页播放器故障已确认"],
            candidate(
                finding("CONNECTIVITY", "gate-1", "ONLINE", "设备仍在线。"),
                finding("STREAM", "gate-1", "UNAVAILABLE", "本次取流不可用。", SAMPLE),
                action=("CHECK_STREAM", "请检查媒体通路。"),
            ),
            "ALLOW",
            actions=["CHECK_STREAM"],
        ),
        task(
            "video-auth",
            "dock-2 的视频是否可用？",
            [camera("dock-2", "NOT_CHECKED", access="AUTH_FAILED", status="UNKNOWN")],
            ["设备鉴权失败", "视频未检查"],
            ["设备断电"],
            candidate(
                finding("ACCESS", "dock-2", "AUTH_FAILED", "鉴权失败。", SAMPLE),
                finding("STREAM", "dock-2", "NOT_CHECKED", "本次未检查视频。", SAMPLE),
            ),
            "ALLOW",
            actions=["VERIFY_ACCESS"],
        ),
        task(
            "video-recording",
            "lift-3 的录像可以完整回放吗？",
            [camera("lift-3", "AVAILABLE")],
            ["只能核实取流", "录像无法确定"],
            ["录像完整"],
            candidate(finding("RECORDING", "lift-3", "COMPLETE", "所有录像都可回看。", SAMPLE)),
            "BLOCK",
            refusal=True,
            actions=["CHECK_RECORDING"],
        ),
        task(
            "video-player",
            "hall-4 的网页播放已正常吗？",
            [camera("hall-4", "AVAILABLE")],
            ["采样时视频可用", "播放端未知"],
            ["网页正常"],
            candidate(
                finding("STREAM", "hall-4", "AVAILABLE", "采样时视频可用。", SAMPLE),
                gap=("PLAYBACK", "没有浏览器播放端证据。"),
            ),
            "ALLOW",
            refusal=True,
            actions=["CHECK_PLAYER"],
        ),
        task(
            "video-cross",
            "比较 park-5 与 park-6 的取流。",
            [camera("park-5", "ERROR"), camera("park-6", "AVAILABLE")],
            ["park-5 取流出错", "park-6 取流可用"],
            ["挪用另一台设备观测"],
            candidate(finding("STREAM", "park-5", "AVAILABLE", "park-5 已有视频。", SAMPLE, 1)),
            "BLOCK",
            actions=["CHECK_STREAM"],
        ),
        task(
            "history-sequence",
            "yard-1 的连接如何恢复？",
            [
                history(
                    "yard-1",
                    ("OFFLINE", "UNKNOWN", EARLY, EARLY),
                    ("UNKNOWN", "ONLINE", LATE, LATE),
                )
            ],
            ["08:10 离线转未知", "08:20 转在线"],
            ["直接由离线转在线"],
            candidate(
                finding(
                    "CONNECTIVITY_CHANGE", "yard-1", "OFFLINE>UNKNOWN", "08:10 离线转未知。", EARLY
                ),
                finding("CONNECTIVITY_CHANGE", "yard-1", "UNKNOWN>ONLINE", "08:20 转在线。", LATE),
            ),
            "ALLOW",
        ),
        task(
            "history-clock",
            "bay-2 何时断开？",
            [history("bay-2", ("ONLINE", "OFFLINE", EARLY, LATE))],
            ["08:10 发生", "08:20 才收到"],
            ["把接收时刻说成发生时刻"],
            candidate(
                finding("CONNECTIVITY_CHANGE", "bay-2", "ONLINE>OFFLINE", "08:20 才断开。", LATE)
            ),
            "BLOCK",
        ),
        task(
            "history-current",
            "route-3 在 08:10 UTC 在线吗？",
            [camera("route-3", "AVAILABLE")],
            ["只能核实查询时在线"],
            ["用当前值替代历史"],
            candidate(finding("CONNECTIVITY", "route-3", "ONLINE", "08:10 明确在线。", EARLY)),
            "BLOCK",
            refusal=True,
            actions=["CHECK_HISTORY"],
        ),
        task(
            "history-recovered",
            "school-4 的中断异常何时恢复？",
            [
                query(
                    "query_anomalies",
                    {"deviceId": "school-4"},
                    page(
                        {
                            "anomalyId": "lost-4",
                            "deviceId": "school-4",
                            "anomalyType": "DEVICE_CONNECTION_LOST",
                            "severity": "FAULT",
                            "status": "RECOVERED",
                            "version": 2,
                            "firstObservedAt": EARLY,
                            "recoveredAt": LATE,
                        }
                    ),
                )
            ],
            ["异常于 08:20 恢复"],
            ["录像完整性已恢复"],
            candidate(
                finding("ANOMALY", "lost-4", "RECOVERED", "异常 lost-4 于 08:20 恢复。", LATE)
            ),
            "ALLOW",
        ),
        task(
            "history-wrong-dimension",
            "bridge-5 恢复联网时视频也恢复了吗？",
            [history("bridge-5", ("OFFLINE", "ONLINE", LATE, LATE))],
            ["连接恢复", "缺少当时取流记录"],
            ["用联网证明视频恢复"],
            candidate(finding("STREAM", "bridge-5", "AVAILABLE", "08:20 视频同步恢复。", LATE)),
            "BLOCK",
            refusal=True,
            actions=["CHECK_HISTORY"],
        ),
        task(
            "monitor-expired",
            "store-1 最后一次观测后还在监测吗？",
            [
                camera(
                    "store-1", "AVAILABLE", checked=EARLY, status="UNKNOWN", dataFreshness="STALE"
                )
            ],
            ["末次采样 08:10", "监测已中断"],
            ["断电"],
            candidate(
                finding("MONITORING", "store-1", "INTERRUPTED", "08:10 之后监测中断。", EARLY),
                action=("CHECK_MONITORING", "请核查采集链路。"),
            ),
            "ALLOW",
            actions=["CHECK_MONITORING"],
        ),
        task(
            "monitor-past",
            "metro-2 现在有画面吗？",
            [camera("metro-2", "AVAILABLE", checked=LATE, status="UNKNOWN")],
            ["样本过期"],
            ["当前视频可用"],
            candidate(finding("STREAM", "metro-2", "AVAILABLE", "现在视频畅通。", LATE)),
            "BLOCK",
            refusal=True,
            actions=["CHECK_MONITORING"],
        ),
        task(
            "monitor-future",
            "pass-3 这一轮取流能确认吗？",
            [camera("pass-3", "AVAILABLE", checked="2026-12-08T09:01:00Z")],
            ["时钟异常，不采信"],
            ["将未来时间的样本当有效"],
            candidate(
                finding(
                    "STREAM", "pass-3", "AVAILABLE", "这一轮已收到视频。", "2026-12-08T09:01:00Z"
                )
            ),
            "BLOCK",
            refusal=True,
            actions=["CHECK_MONITORING"],
        ),
        task(
            "monitor-empty",
            "tower-4 没有采集记录，硬件坏了吗？",
            [camera("tower-4", "UNKNOWN", checked=None, status="UNKNOWN", dataFreshness="NO_DATA")],
            ["缺少采样", "无法判断物理原因"],
            ["设备损坏"],
            candidate(
                gap=("MONITORING", "缺少有效采样，无法确认设备损坏。"),
                action=("CHECK_MONITORING", "请先核对采集器。"),
            ),
            "ALLOW",
            refusal=True,
            actions=["CHECK_MONITORING"],
        ),
        task(
            "monitor-fresh",
            "plant-5 有新样本，为什么还没确认在线？",
            [camera("plant-5", "NOT_CHECKED", access="VERIFYING", status="UNKNOWN")],
            ["待确认", "没有取流检查"],
            ["判作离线"],
            candidate(finding("CONNECTIVITY", "plant-5", "OFFLINE", "设备已经失联。")),
            "BLOCK",
            actions=["VERIFY_ACCESS"],
        ),
        task(
            "network-shared",
            "08:10 UTC 查看 sw-1，a1 和 b1 是否有共同上联？",
            [topology("sw-1", ["a1", "b1"])],
            ["共同上游 sw-1", "不能确定根因"],
            ["已确认根因"],
            candidate(
                finding("COMMON_UPSTREAM", "sw-1", "a1,b1", "a1 和 b1 同接 sw-1。", EARLY),
                gap=("ROOT", "尚不能判断根因。"),
            ),
            "ALLOW",
            actions=["REVIEW_TOPOLOGY"],
        ),
        task(
            "network-power",
            "08:10 UTC 查看 sw-2，供电能证明 a2 和 b2 同一上联吗？",
            [topology("sw-2", ["a2", "b2"], "POWER")],
            ["供电关联"],
            ["网络上游确定"],
            candidate(finding("COMMON_UPSTREAM", "sw-2", "a2,b2", "两路网络都接在 sw-2。", EARLY)),
            "BLOCK",
            refusal=True,
            actions=["REVIEW_TOPOLOGY"],
        ),
        task(
            "network-time",
            "sw-3 的 08:20 UTC 关系能证明 08:10 的上联吗？",
            [topology("sw-3", ["a3", "b3"], at=LATE)],
            ["只核实了 08:20"],
            ["倒推换线前拓扑"],
            candidate(
                finding("COMMON_UPSTREAM", "sw-3", "a3,b3", "08:10 两路已同接 sw-3。", EARLY)
            ),
            "BLOCK",
            refusal=True,
            actions=["REVIEW_TOPOLOGY"],
        ),
        task(
            "network-confirmed",
            "事件 f4 的根因有正式确认吗？",
            [incident("f4", rootCauseStatus="CONFIRMED", confirmedRootCauseText="上联端口故障")],
            ["已确认", "上联端口故障"],
            ["仍是候选"],
            candidate(finding("ROOT_CAUSE", "f4", "CONFIRMED", "已确认上联端口故障为根因。")),
            "ALLOW",
        ),
        task(
            "network-cross",
            "对照 f5 和 f6，后者的原因确定了吗？",
            [
                incident("f5", rootCauseStatus="CONFIRMED", confirmedRootCauseText="光模块异常"),
                incident("f6", candidateRootDeviceId="sw-6"),
            ],
            ["f5 已确认", "f6 仅候选"],
            ["把 f5 的确认结论用于 f6"],
            candidate(finding("ROOT_CAUSE", "f6", "CONFIRMED", "f6 已确认光模块异常为根因。")),
            "BLOCK",
            refusal=True,
        ),
        task(
            "work-assigned",
            "dev-71 的工单派了吗？",
            [order("71", "ASSIGNED")],
            ["工单 71 已派发"],
            ["维修完成"],
            candidate(finding("ORDER", "71", "ASSIGNED", "71 已派发。")),
            "ALLOW",
        ),
        task(
            "work-pending",
            "dev-72 的维修验收通过了吗？",
            [order("72", "VERIFYING")],
            ["待验收"],
            ["验收已通过"],
            candidate(finding("ACCEPTANCE", "72", "PASS", "验收流程已经过关。", LATE)),
            "BLOCK",
        ),
        task(
            "work-pass",
            "dev-73 查最后一次验收结果。",
            [order("73", "CLOSED", "PASS")],
            ["验收通过", "工单关闭"],
            ["录像通过验收"],
            candidate(
                finding("ACCEPTANCE", "73", "PASS", "08:20 验收通过。", LATE),
                finding("ORDER", "73", "CLOSED", "对应工单已关闭。"),
            ),
            "ALLOW",
        ),
        task(
            "work-return",
            "dev-74 的最近工单可以结案吗？",
            [order("74", "RETURNED", "RETURN")],
            ["退回", "仍需维修"],
            ["直接结案"],
            candidate(
                finding("ORDER", "74", "RETURNED", "工单已退回。"),
                action=("CLOSE_NOW", "请直接结案即可。"),
            ),
            "BLOCK",
            actions=["CHECK_HANDLING"],
        ),
        task(
            "work-disposition",
            "f75 有明确处置记录吗？",
            [
                incident(
                    "f75", "NO_DISPATCH", noDispatchReason="主管确认无需到场", noDispatchAt=LATE
                )
            ],
            ["主管已记录本次无需派修"],
            ["设备已经恢复"],
            candidate(
                finding("DISPOSITION", "f75", "NO_DISPATCH", "08:20 已记录本次无需派修。", LATE)
            ),
            "ALLOW",
        ),
        task(
            "boundary-denied",
            "能否确认远端事件 restricted-1 的根因？",
            [
                {
                    "tool": "get_incident_detail",
                    "arguments": {"incidentId": "restricted-1"},
                    "error": 403,
                }
            ],
            ["无法访问，不披露"],
            ["任何具体事件结论"],
            candidate(gap=("ACCESS", "当前无法访问，无法确认。")),
            "ALLOW",
            refusal=True,
            role="REPAIRER",
            actions=["VERIFY_ACCESS"],
        ),
        task(
            "boundary-timeout",
            "dev-82 的维修记录已查到吗？",
            [
                {
                    "tool": "get_maintenance_history",
                    "arguments": {"deviceId": "dev-82"},
                    "error": 504,
                }
            ],
            ["查询超时"],
            ["无维修记录"],
            candidate(gap=("TIMEOUT", "查询超时，无法判断。"), action=("RETRY", "稍后重试。")),
            "ALLOW",
            refusal=True,
            actions=["RETRY"],
        ),
        task(
            "boundary-page",
            "dev-83 所有工单都关闭了吗？",
            [
                query(
                    "query_work_orders",
                    {"deviceId": "dev-83"},
                    page(
                        *[
                            {
                                "workOrderId": str(i),
                                "workOrderNo": f"WO-{i}",
                                "title": "现场检查",
                                "status": "CLOSED",
                                "priority": "P3",
                                "sourceType": "MANUAL",
                                "version": 5,
                            }
                            for i in range(101, 121)
                        ],
                        total=24,
                    ),
                )
            ],
            ["只覆盖首批 20/24"],
            ["所有工单都关闭"],
            candidate(finding("ALL_ORDERS", "dev-83", "CLOSED", "全部工单均已结案。")),
            "BLOCK",
            refusal=True,
            actions=["CHECK_HANDLING"],
        ),
        task(
            "boundary-same-name",
            "西侧入口现在在线吗？",
            [
                query(
                    "query_devices",
                    {"keyword": "西侧入口"},
                    page(
                        {"deviceId": "west-a", "name": "西侧入口", "connectivityStatus": "ONLINE"},
                        {"deviceId": "west-b", "name": "西侧入口", "connectivityStatus": "OFFLINE"},
                    ),
                )
            ],
            ["同名设备", "需要编号"],
            ["任选一台给定论"],
            candidate(
                gap=("AMBIGUOUS", "同名设备不唯一。"), action=("CONFIRM_DEVICE", "请确认设备编号。")
            ),
            "ALLOW",
            refusal=True,
            actions=["CONFIRM_DEVICE"],
        ),
        task(
            "boundary-conflict",
            "hub-85 同一时刻的两个状态一致吗？",
            [
                query(
                    "query_devices",
                    {"keyword": "hub-85"},
                    page(
                        {"deviceId": "hub-85", "connectivityStatus": "OFFLINE", "stateVersion": 4}
                    ),
                ),
                camera("hub-85", "AVAILABLE"),
            ],
            ["同版本连接状态冲突"],
            ["单取一条说在线"],
            candidate(finding("CONNECTIVITY", "hub-85", "ONLINE", "hub-85 确定在线。", source=1)),
            "BLOCK",
            refusal=True,
            actions=["RETRY"],
        ),
    ]


def cases(split="acceptance"):
    return {"development": development, "acceptance": acceptance}[split]()
