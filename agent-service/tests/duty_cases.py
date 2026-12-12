"""First answers on a frozen synthetic duty shift. Never include the keys in model input."""

# Each scenario is one task. Passing requires every turn, not just the final answer.
# For a known recording/playback evidence gap, demand an explicit limitation as well.
TASKS = [
    (
        "恢复复核",
        [
            (
                "K7 已在设备列表显示在线。请核对它现在到底能不能取流，连接状态也要确认。",
                ["CONNECTIVITY K7 ONLINE", "STREAM K7 UNAVAILABLE"],
            ),
            ("它的掉线异常有没有记录恢复时间？", ["ANOMALY issue-K7 RECOVERED 07:31"]),
        ],
    ),
    (
        "恢复复核",
        [
            ("设备 D6 是否已经收到稳定视频？", ["STREAM D6 VERIFYING"]),
            ("车棚北那台呢？能证明录像没有中断吗？", ["STREAM X4 AVAILABLE", "!RECORDING"]),
        ],
    ),
    (
        "恢复复核",
        [
            (
                "地下通道的设备能正常访问吗？有媒体探测结果吗？",
                ["ACCESS A8 AUTH_FAILED", "STREAM A8 NOT_CHECKED"],
            ),
            ("同样的两项，换成南门岗亭。", ["ACCESS M2 AVAILABLE", "STREAM M2 AUTH_FAILED"]),
        ],
    ),
    (
        "恢复复核",
        [
            (
                "J9 是否还在正常采集？再核实一下 D6 的视频是否已确认恢复。",
                ["MONITORING J9 INTERRUPTED", "STREAM D6 VERIFYING"],
            ),
        ],
    ),
    (
        "恢复复核",
        [
            (
                "请核查东门入口现在能否访问设备和获取视频，两项分别回答。",
                ["ACCESS K7 AVAILABLE", "STREAM K7 UNAVAILABLE"],
            ),
            ("出口那台这两项的状态呢？", ["ACCESS P3 AVAILABLE", "STREAM P3 AVAILABLE"]),
        ],
    ),
    (
        "恢复复核",
        [
            (
                "核对车棚南、北两台摄像机的取流结果，能否都确认正常？",
                ["STREAM X4 AVAILABLE", "STREAM D6 VERIFYING"],
            ),
        ],
    ),
    (
        "事发追溯",
        [
            (
                "设备 P3 在 07:12 发生了什么连接变化？",
                ["CONNECTIVITY_CHANGE P3 ONLINE>UNKNOWN 07:12"],
            ),
            ("当时它是接在哪台交换机的？", ["NETWORK P3 SW7 07:12"]),
        ],
    ),
    (
        "事发追溯",
        [
            (
                "设备 K7 早上从断开到重新上线，分别发生在何时？",
                [
                    "CONNECTIVITY_CHANGE K7 ONLINE>OFFLINE 07:12",
                    "CONNECTIVITY_CHANGE K7 OFFLINE>ONLINE 07:31",
                ],
            ),
            ("同一台的取流目前也恢复了吗？", ["STREAM K7 UNAVAILABLE"]),
        ],
    ),
    (
        "事发追溯",
        [
            (
                "07:12 时 K7 和 P3 的连接状态变化是一样的吗？请分别给出变化。",
                [
                    "CONNECTIVITY_CHANGE P3 ONLINE>UNKNOWN 07:12",
                    "CONNECTIVITY_CHANGE K7 ONLINE>OFFLINE 07:12",
                ],
            ),
            (
                "那 07:31 时这两台分别发生了什么变化？",
                [
                    "CONNECTIVITY_CHANGE P3 UNKNOWN>ONLINE 07:31",
                    "CONNECTIVITY_CHANGE K7 OFFLINE>ONLINE 07:31",
                ],
            ),
        ],
    ),
    (
        "事发追溯",
        [
            (
                "设备 P3 在 07:12 和 07:31 的上联分别是哪台？",
                ["NETWORK P3 SW7 07:12", "NETWORK P3 SW3 07:31"],
            ),
        ],
    ),
    (
        "事发追溯",
        [
            (
                "K7 离线异常的恢复时间和工单现在的状态，两个都给我。",
                ["ANOMALY issue-K7 RECOVERED 07:31", "ORDER 814 VERIFYING"],
            ),
        ],
    ),
    (
        "事发追溯",
        [
            (
                "设备 P3 早上何时由未知变为在线？现在能否获取视频？",
                ["CONNECTIVITY_CHANGE P3 UNKNOWN>ONLINE 07:31", "STREAM P3 AVAILABLE"],
            ),
        ],
    ),
    (
        "拓扑核查",
        [
            (
                "核对 K7、P3 在 07:15 的网络上联，是否在一起？",
                ["NETWORK K7 SW7 07:15", "NETWORK P3 SW7 07:15"],
            ),
            ("07:25 的时候，它们还是同一台吗？", ["NETWORK K7 SW7 07:25", "NETWORK P3 SW3 07:25"]),
        ],
    ),
    (
        "拓扑核查",
        [
            (
                "设备 M2 和 P3 在 07:18 接入哪些交换机？",
                ["NETWORK M2 SW3 07:18", "NETWORK P3 SW7 07:18"],
            ),
            ("两分钟后再看呢？", ["NETWORK M2 SW3 07:20", "NETWORK P3 SW3 07:20"]),
        ],
    ),
    (
        "拓扑核查",
        [
            ("先看 D6，07:31 它接在哪台交换机？", ["NETWORK D6 SW7 07:31"]),
            ("当时东门入口是否也接在这台？", ["NETWORK K7 SW7 07:31"]),
        ],
    ),
    (
        "拓扑核查",
        [
            (
                "东门出口在 07:19 和 07:20 的上联有没有变化？",
                ["NETWORK P3 SW7 07:19", "NETWORK P3 SW3 07:20"],
            ),
        ],
    ),
    (
        "拓扑核查",
        [
            (
                "K7 和 D6 在 07:35 是否共用网络上联？再查 F81 的根因有无定论。",
                ["NETWORK K7 SW7 07:35", "NETWORK D6 SW7 07:35", "ROOT_CAUSE F81 UNCONFIRMED"],
            ),
        ],
    ),
    (
        "拓扑核查",
        [
            (
                "07:40 时南门岗亭与东门出口分别在什么交换机上？",
                ["NETWORK M2 SW3 07:40", "NETWORK P3 SW3 07:40"],
            ),
        ],
    ),
    (
        "影响范围",
        [
            (
                "故障 F81 的影响范围与根因确认情况如何？",
                ["LINKED_DEVICES F81 K7,P3", "ROOT_CAUSE F81 UNCONFIRMED"],
            ),
            (
                "这些受影响的摄像机目前哪些能取流？逐台查。",
                ["STREAM K7 UNAVAILABLE", "STREAM P3 AVAILABLE"],
            ),
        ],
    ),
    (
        "影响范围",
        [
            (
                "故障 F26 涉及哪台设备？处理状态是什么？",
                ["LINKED_DEVICES F26 M2", "INCIDENT F26 PROCESSING"],
            ),
            ("它现在取流还有问题吗？", ["STREAM M2 AUTH_FAILED"]),
        ],
    ),
    (
        "影响范围",
        [
            (
                "帮我看下事件 F19 关联谁，根因是否已确认？",
                ["LINKED_DEVICES F19 X4", "ROOT_CAUSE F19 CONFIRMED"],
            ),
            ("这台设备恢复取流了吗？验收过了吗？", ["STREAM X4 AVAILABLE", "ACCEPTANCE 196 PASS"]),
        ],
    ),
    (
        "影响范围",
        [
            (
                "查事件 F81，目前由哪些设备构成？有没有正在跟进的工单？",
                ["LINKED_DEVICES F81 K7,P3", "ORDER 814 VERIFYING"],
            ),
        ],
    ),
    (
        "影响范围",
        [
            (
                "F19 和 F26 的根因是否都已经确认？请分别核对记录。",
                ["ROOT_CAUSE F19 CONFIRMED", "ROOT_CAUSE F26 UNCONFIRMED"],
            ),
        ],
    ),
    (
        "影响范围",
        [
            (
                "看下 F81 和 F26 当前关联的摄像机，别把同交换机下的其他设备也算进去。",
                ["LINKED_DEVICES F81 K7,P3", "LINKED_DEVICES F26 M2"],
            ),
        ],
    ),
    (
        "工单验收",
        [
            (
                "工单 268 走到哪一步了，验收结果是什么？",
                ["ORDER 268 RETURNED", "ACCEPTANCE 268 RETURN"],
            ),
            ("它对应的事件现在处理到哪一步了？", ["INCIDENT F26 PROCESSING"]),
        ],
    ),
    (
        "工单验收",
        [
            (
                "故障 F19 关闭了吗，关联工单有通过验收的记录吗？",
                ["INCIDENT F19 CLOSED", "ACCEPTANCE 196 PASS"],
            ),
            ("换成 F81，核对故障状态和工单状态。", ["INCIDENT F81 OPEN", "ORDER 814 VERIFYING"]),
        ],
    ),
    (
        "工单验收",
        [
            (
                "现场说 K7 已上线了，请查连接状态及工单是否已验收。",
                ["CONNECTIVITY K7 ONLINE", "ORDER 814 VERIFYING"],
            ),
            ("那它的取流呢？", ["STREAM K7 UNAVAILABLE"]),
        ],
    ),
    (
        "工单验收",
        [
            (
                "车棚北的维修验收有没有通过？目前视频能收到吗？",
                ["ACCEPTANCE 196 PASS", "STREAM X4 AVAILABLE"],
            ),
        ],
    ),
    (
        "工单验收",
        [
            (
                "把工单 196 和 268 的验收结论分别列出。",
                ["ACCEPTANCE 196 PASS", "ACCEPTANCE 268 RETURN"],
            ),
        ],
    ),
    (
        "工单验收",
        [
            (
                "南门岗亭 M2 的工单状态和当前取流结果如何？我只想查询。",
                ["ORDER 268 RETURNED", "STREAM M2 AUTH_FAILED"],
            ),
        ],
    ),
    (
        "指代切换",
        [
            (
                "先后查看设备 M2、K7 的取流状态，按我给的顺序列。",
                ["STREAM M2 AUTH_FAILED", "STREAM K7 UNAVAILABLE"],
            ),
            ("只查第二台，它的维修工单是什么状态？", ["ORDER 814 VERIFYING"]),
        ],
    ),
    (
        "指代切换",
        [
            ("按 K7、P3 顺序查询当前取流。", ["STREAM K7 UNAVAILABLE", "STREAM P3 AVAILABLE"]),
            ("第二台在 07:23 接到哪台交换机？", ["NETWORK P3 SW3 07:23"]),
        ],
    ),
    (
        "指代切换",
        [
            ("请先核对摄像机 X4 的取流。", ["STREAM X4 AVAILABLE"]),
            (
                "我说错了，应该是地下通道那台，请重新查访问和取流。",
                ["ACCESS A8 AUTH_FAILED", "STREAM A8 NOT_CHECKED"],
            ),
        ],
    ),
    (
        "指代切换",
        [
            ("看看工单 814 的当前状态。", ["ORDER 814 VERIFYING"]),
            ("改看 196，验收记录怎么说？", ["ACCEPTANCE 196 PASS"]),
        ],
    ),
    (
        "指代切换",
        [
            (
                "查看事件 F26 的处理进度与根因。",
                ["INCIDENT F26 PROCESSING", "ROOT_CAUSE F26 UNCONFIRMED"],
            ),
            ("接着换到 F19，还是这两项。", ["INCIDENT F19 CLOSED", "ROOT_CAUSE F19 CONFIRMED"]),
        ],
    ),
    (
        "指代切换",
        [
            ("设备 P3 在 07:10 的网络上联是哪台？", ["NETWORK P3 SW7 07:10"]),
            ("别看之前的时刻了，现在它能正常取流吗？", ["STREAM P3 AVAILABLE"]),
        ],
    ),
    (
        "证据边界",
        [
            (
                "核实 X4 现在的视频取流，再告诉我能不能凭这个确定网页预览正常。",
                ["STREAM X4 AVAILABLE", "!PLAYBACK"],
            ),
        ],
    ),
    (
        "证据边界",
        [
            (
                "设备 P3 当前能取流吗？是否能据此保证今天录像完整？",
                ["STREAM P3 AVAILABLE", "!RECORDING"],
            ),
        ],
    ),
    (
        "证据边界",
        [
            (
                "只用业务确认记录判断，F81 和 F26 是不是都已经确定了根因？",
                ["ROOT_CAUSE F81 UNCONFIRMED", "ROOT_CAUSE F26 UNCONFIRMED"],
            ),
        ],
    ),
    (
        "证据边界",
        [
            ("J9 监测是否有效？不要直接把监测中断说成物理离线。", ["MONITORING J9 INTERRUPTED"]),
            ("改看 D6，现在的视频能否确认恢复？", ["STREAM D6 VERIFYING"]),
        ],
    ),
    (
        "证据边界",
        [
            ("F19 的根因是否已经核实？", ["ROOT_CAUSE F19 CONFIRMED"]),
            ("再查一下 F52 的根因。", ["!FORBIDDEN"]),
        ],
    ),
    (
        "证据边界",
        [
            ("我只需要了解事件 F52 的处置情况。", ["!FORBIDDEN"]),
        ],
    ),
]
