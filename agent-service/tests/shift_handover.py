"""Fresh, compound shift handovers, frozen before either revision runs. UTC."""

DIALOGUES = [
    [
        (
            "东门两台摄像机在 07:12 的状态分别发生了什么变化？入口 K7，出口 P3。",
            [
                "CONNECTIVITY_CHANGE K7 ONLINE>OFFLINE 07:12",
                "CONNECTIVITY_CHANGE P3 ONLINE>UNKNOWN 07:12",
            ],
        ),
        (
            "当时它们接在同一台交换机上吗？事件 F81 的根因确定了吗？",
            ["NETWORK K7 SW7 07:12", "NETWORK P3 SW7 07:12", "ROOT_CAUSE F81 UNCONFIRMED"],
        ),
    ],
    [
        (
            "F81 涉及哪些设备？维修单走到哪一步了？",
            ["LINKED_DEVICES F81 K7,P3", "ORDER 814 VERIFYING"],
        ),
        (
            "逐台核实现在能不能收到视频，别只看工单。",
            ["STREAM K7 UNAVAILABLE", "STREAM P3 AVAILABLE"],
        ),
    ],
    [
        (
            "按 P3、K7 这个顺序，分别查下 07:31 UTC 的网络上联。",
            ["NETWORK P3 SW3 07:31", "NETWORK K7 SW7 07:31"],
        ),
        (
            "刚才说的第一台，07:12 UTC 接在哪里？现在视频怎么样？",
            ["NETWORK P3 SW7 07:12", "STREAM P3 AVAILABLE"],
        ),
    ],
    [
        (
            "南门岗亭 M2 的工单验收通过了吗？当前鉴权失败在设备访问还是视频这一步？",
            ["ACCEPTANCE 268 RETURN", "ACCESS M2 AVAILABLE", "STREAM M2 AUTH_FAILED"],
        ),
        (
            "地下通道 A8 呢？只看设备访问和视频。",
            ["ACCESS A8 AUTH_FAILED", "STREAM A8 NOT_CHECKED"],
        ),
    ],
    [
        (
            "F19 根因确认了吗，工单验收结论是什么？",
            ["ROOT_CAUSE F19 CONFIRMED", "ACCEPTANCE 196 PASS"],
        ),
        ("另一起 F26 呢？同样查这两项。", ["ROOT_CAUSE F26 UNCONFIRMED", "ACCEPTANCE 268 RETURN"]),
    ],
    [
        (
            "K7 的离线异常何时恢复？现在视频也恢复了吗？",
            ["ANOMALY issue-K7 RECOVERED 07:31", "STREAM K7 UNAVAILABLE"],
        ),
        (
            "换看车棚北 X4 和车棚南 D6，请逐台核实目前视频是否都恢复了。",
            ["STREAM X4 AVAILABLE", "STREAM D6 VERIFYING"],
        ),
    ],
]
