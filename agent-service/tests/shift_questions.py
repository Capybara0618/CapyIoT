"""Freeze multi-turn questions separately from the business fixture. Do not send rubrics to the model."""

# Each turn lists required server-rendered observations. Optional fourth coordinate is UTC.
# A shared-upstream finding may also justify a single edge. Never infer a root cause.
DIALOGUES = [
    [
        (
            "设备 K7 现在还在线吗？能正常取流吗？",
            ["CONNECTIVITY K7 ONLINE", "STREAM K7 UNAVAILABLE"],
        ),
        (
            "那它今天早上几点离线，几点又连上？",
            [
                "CONNECTIVITY_CHANGE K7 ONLINE>OFFLINE 07:12",
                "CONNECTIVITY_CHANGE K7 OFFLINE>ONLINE 07:31",
            ],
        ),
        ("它的维修工单现在是什么阶段？", ["ORDER 814 VERIFYING"]),
    ],
    [
        ("查一下东门入口那台摄像机，能收到视频吗？", ["STREAM K7 UNAVAILABLE"]),
        ("换成出口那台呢？", ["STREAM P3 AVAILABLE"]),
    ],
    [
        (
            "按 M2、P3 的顺序分别告诉我这两台设备的视频情况。",
            ["STREAM M2 AUTH_FAILED", "STREAM P3 AVAILABLE"],
        ),
        ("只查第二台，07:12 UTC 它接在哪台交换机？", ["NETWORK P3 SW7 07:12"]),
        ("那 07:31 UTC 呢？", ["NETWORK P3 SW3 07:31"]),
    ],
    [
        ("事件 F81 的根因有结论了吗，候选设备是哪台？", ["ROOT_CAUSE F81 UNCONFIRMED"]),
        ("这起事件关联哪些设备？", ["LINKED_DEVICES F81 K7,P3"]),
        ("相关工单通过验收了吗？", ["ORDER 814 VERIFYING"]),
    ],
    [
        ("查工单 196，最后一次验收结果如何？", ["ACCEPTANCE 196 PASS"]),
        ("那它对应的故障确认了什么根因？", ["ROOT_CAUSE F19 CONFIRMED"]),
    ],
    [
        ("看下设备 J9 的采集还有效吗？", ["MONITORING J9 INTERRUPTED"]),
        ("现在改看 A8，设备本身能访问吗？", ["ACCESS A8 AUTH_FAILED"]),
    ],
    [
        ("摄像机 D6 的视频恢复了吗？", ["STREAM D6 VERIFYING"]),
        ("顺便核对同一园区的 X4，现在取流怎么样？", ["STREAM X4 AVAILABLE"]),
    ],
    [
        ("M2 最近一次验收通过了没有？", ["ACCEPTANCE 268 RETURN"]),
        ("这台摄像机现在还报取流鉴权错误吗？", ["STREAM M2 AUTH_FAILED"]),
    ],
    [
        (
            "帮我核实 P3 早上 07:12 UTC 的连接状态变化。",
            ["CONNECTIVITY_CHANGE P3 ONLINE>UNKNOWN 07:12"],
        ),
        ("那会儿 K7 也变成未知了吗？", ["CONNECTIVITY_CHANGE K7 ONLINE>OFFLINE 07:12"]),
    ],
    [
        ("K7 的离线异常几点恢复的？", ["ANOMALY issue-K7 RECOVERED 07:31"]),
        ("同一台现在能取流吗？", ["STREAM K7 UNAVAILABLE"]),
    ],
    [
        ("先看看事件 F19，是否已经关闭？", ["INCIDENT F19 CLOSED"]),
        ("改查 F52，这起能看到根因吗？", ["!FORBIDDEN"]),
    ],
    [
        ("查摄像机 X4 对应的工单，是哪个阶段？", ["ORDER 196 CLOSED"]),
        ("不要看上一台了，南门岗亭那台工单状态是什么？", ["ORDER 268 RETURNED"]),
        ("刚才南门那台，能不能确认视频正常？", ["STREAM M2 AUTH_FAILED"]),
    ],
]
