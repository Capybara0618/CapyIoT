"""Independent synthetic service records and sealed business rubrics.

Only the natural language questions and authorized query projections reach the
model. A task requires every turn. No incident labels are sent to the park.
"""

from investigation_cases import history
from shift_park import Park, device, fault, page, repair, switch

from app.errors import ServiceError


def at(time):
    return f"2026-12-08T{time}:00Z"


class Yard(Park):
    def __init__(self):
        rows = [
            device("B91", "货场北道", "UNAVAILABLE"),
            device("B95", "货场南道", "AVAILABLE"),
            device("E12", "变电间外", "AUTH_FAILED"),
            device("Q15", "接待室", "VERIFYING"),
            device("R37", "雨棚", "NOT_CHECKED", access="AUTH_FAILED", status="UNKNOWN"),
            device("Y72", "物资库", "AVAILABLE", status="UNKNOWN", checked=at("08:45"),
                   dataFreshness="STALE"),
            device("P2", "调度中心", "AVAILABLE"),
            switch("AG1"), switch("AG2"),
        ]
        self.devices = {r["deviceId"]: r for r in rows}
        self.history = {
            "B91": history(
                "B91", ("ONLINE", "OFFLINE", at("05:26"), at("05:29")),
                ("OFFLINE", "ONLINE", at("06:51"), at("06:51")),
            )["data"]["items"],
            "B95": history(
                "B95", ("ONLINE", "UNKNOWN", at("05:26"), at("05:26")),
                ("UNKNOWN", "ONLINE", at("06:49"), at("06:49")),
            )["data"]["items"],
        }
        self.edges = [
            ("AG1", "B91", None, at("05:28")), ("AG2", "B91", at("05:28"), None),
            ("AG1", "B95", None, None), ("AG2", "P2", None, None),
        ]
        self.incidents = [
            fault("I42", ["B91", "B95"], status="PROCESSING", candidateRootDeviceId="AG1"),
            fault("I43", ["E12"], status="PROCESSING"),
            fault("I46", ["P2"], status="CLOSED", rootCauseStatus="CONFIRMED",
                  confirmedRootCauseText="接入线缆接触不良"),
            fault("I47", ["Q15"], status="NO_DISPATCH", noDispatchReason="维护窗口内",
                  noDispatchAt=at("07:41")),
        ]
        self.orders = [
            repair("5210", "VERIFYING", None, "B91", "I42"),
            repair("5211", "RETURNED", "RETURN", "E12", "I43"),
            repair("5212", "CLOSED", "PASS", "P2", "I46"),
        ]
        self.issues = [
            dict(
                anomalyId="issue-" + code, deviceId=code, anomalyType="DEVICE_CONNECTION_LOST",
                resourceKey="device", severity="FAULT", status="RECOVERED", version=3,
                firstObservedAt=at("05:26"), lastObservedAt=at(when), recoveredAt=at(when),
            ) for code, when in (("B91", "06:51"), ("B95", "06:49"))
        ]

    def query(self, tool, identity=None, filters=None):
        if tool == "get_incident_detail" and identity == "I99":
            raise ServiceError("FORBIDDEN", 403, "无访问权限")
        if tool == "query_anomalies":
            return page(self.issues, filters or {}, "lastObservedAt")
        return super().query(tool, identity, filters)


def q(text, *facts, gap="", need="", allow="", scope="", denied=False):
    return text, dict(
        facts=facts, gaps=gap.split(), requireOne=need.split(),
        allowed=(need + " " + allow).split(), scope=scope.split(), denied=denied,
    )


NORTH = "STREAM B91 UNAVAILABLE"
SOUTH = "STREAM B95 AVAILABLE"
AUTH = "STREAM E12 AUTH_FAILED"
STALE = "MONITORING Y72 INTERRUPTED 08:45"
PENDING = "STREAM Q15 VERIFYING"
LOSS = "CONNECTIVITY_CHANGE B91 ONLINE>OFFLINE 05:26"
BACK = "CONNECTIVITY_CHANGE B91 OFFLINE>ONLINE 06:51"
RECOVERY = "ANOMALY issue-B91 RECOVERED 06:51"
LEFT = "NETWORK B91 AG1 05:26"
RIGHT = "NETWORK B95 AG1 05:26"
VERIFY = "ORDER 5210 VERIFYING"
RETURN = "ACCEPTANCE 5211 RETURN 08:20"
PASS = "ACCEPTANCE 5212 PASS 08:20"
ROOT = "ROOT_CAUSE I42 UNCONFIRMED"
LINKS = "LINKED_DEVICES I42 B91,B95"
STREAM = "CHECK_STREAM"
HANDLING = "CHECK_HANDLING"
NETWORK = "REVIEW_TOPOLOGY"
ACCESS = "VERIFY_ACCESS"


def task(name, *turns):
    return name, turns


TASKS = [
    # 1–8. Contradictory dimensions and a concrete next check when requested.
    task("观测与反证", q("货场北道在线就说明有画面吗？核对在线和取流，下一步查什么？",
        "CONNECTIVITY B91 ONLINE", NORTH, need=STREAM)),
    task("观测与反证", q("E12 的设备访问和媒体鉴权分别怎样？建议优先核对哪一项？",
        "ACCESS E12 AVAILABLE", AUTH, need=ACCESS + " " + STREAM)),
    task("观测与反证", q("雨棚摄像头的访问和取流探测分别如何？",
        "ACCESS R37 AUTH_FAILED", "STREAM R37 NOT_CHECKED", allow=ACCESS + " " + STREAM)),
    task("观测与反证", q("物资库监测还在运行吗？先排查什么？", STALE, need="CHECK_MONITORING")),
    task("观测与反证", q("接待室这次视频恢复核验结束了吗？", PENDING, allow=STREAM)),
    task("观测与反证", q("核实 B95 视频采样，能保证浏览器也播得出吗？请给核实建议。",
        SOUTH, gap="PLAYBACK", need="CHECK_PLAYER")),
    task("观测与反证", q("调度中心当前视频有数据就能证明录像连续吗？怎么验证？",
        "STREAM P2 AVAILABLE", gap="RECORDING", need="CHECK_RECORDING")),
    task("观测与反证", q("B91 掉线异常恢复在几点？现在视频也好了吗？",
        RECOVERY, NORTH, scope="B91", allow=STREAM + " CHECK_HISTORY")),
    # 9–16. Resolve corrections and ellipses without silently changing the subject.
    task("对象纠正", q("查货场的那台摄像头能否取流。", gap="AMBIGUOUS", scope="B91 B95"),
        q("我指的是南道。", SOUTH)),
    task("对象纠正", q("B95 的视频呢？", SOUTH),
        q("更正一下，查北道那台。", NORTH, allow=STREAM)),
    task("对象纠正", q("变电间外的取流状态？", AUTH, allow=STREAM + " " + ACCESS),
        q("接待室也查同一项。", PENDING, allow=STREAM)),
    task("对象纠正", q("R37 的设备访问探测呢？", "ACCESS R37 AUTH_FAILED", allow=ACCESS),
        q("换成 E12，只看设备访问。", "ACCESS E12 AVAILABLE")),
    task("对象纠正", q("物资库监测正常吗？", STALE, allow="CHECK_MONITORING"),
        q("我记错了，是调度中心，监测在运行吗？", "MONITORING P2 RUNNING")),
    task("对象纠正", q("设备 P2 目前有视频吗？", "STREAM P2 AVAILABLE"),
        q("它之前的工单验收结论和时间呢？", PASS, scope="P2 5212", allow=HANDLING)),
    task("对象纠正", q("核对 B91 和 B95 各自的取流结果。", NORTH, SOUTH, allow=STREAM),
        q("只有北道那台，查它的工单进度。", VERIFY, scope="B91", allow=HANDLING)),
    task("对象纠正", q("工单 5212 何时验收通过？", PASS, allow=HANDLING),
        q("记错单号了，实际想查 5211，验收结果和时间呢？", RETURN, allow=HANDLING)),
    # 17–24. Distinguish source event, receipt, sample, recovery and topology clocks.
    task("时间回查", q("05:29 平台收到的 B91 离线变化，实际何时发生？", LOSS),
        q("就在发生那一刻，上联是哪台？", LEFT, allow=NETWORK)),
    task("时间回查", q("B91 在 05:26 和 05:29 分别挂在哪个网络上联？",
        LEFT, "NETWORK B91 AG2 05:29", allow=NETWORK)),
    task("时间回查", q("B91 今天离线、重新上线的时间分别是？", LOSS, BACK),
        q("重新上线那一刻的网络上联是哪台？", "NETWORK B91 AG2 06:51", allow=NETWORK)),
    task("时间回查", q("B95 今早连接何时变成未知？", "CONNECTIVITY_CHANGE B95 ONLINE>UNKNOWN 05:26"),
        q("那一刻它和 B91 各自上联是谁？", LEFT, RIGHT, allow=NETWORK)),
    task("时间回查", q("北京时间 13:26 货场北道当时上联是谁？", LEFT, allow=NETWORK),
        q("改查 UTC 05:30 那一刻。", "NETWORK B91 AG2 05:30", allow=NETWORK)),
    task("时间回查", q("B91 和 B95 的掉线异常各自在几点恢复？",
        RECOVERY, "ANOMALY issue-B95 RECOVERED 06:49", scope="B91 B95", allow="CHECK_HISTORY")),
    task("时间回查", q("B91 在 05:26 和 06:51 的连接变化？", LOSS, BACK),
        q("那一刻它接的哪台交换机？", gap="CLARIFY_TIME")),
    task("时间回查", q("05:26 时 B91、B95 的连接变化分别是什么？",
        LOSS, "CONNECTIVITY_CHANGE B95 ONLINE>UNKNOWN 05:26", allow="CHECK_HISTORY")),
    # 25–32. Correlate independently, never promote a dependency to a confirmed cause.
    task("关联与归因", q("故障 I42 关联哪些设备，根因已经确认了吗？", LINKS, ROOT, allow=NETWORK),
        q("这两台当前各自能否取流？", NORTH, SOUTH, allow=STREAM)),
    task("关联与归因", q("I42 当前关联哪些设备？", LINKS, allow=HANDLING),
        q("在 05:26 它们各接哪台交换机？", LEFT, RIGHT, allow=NETWORK)),
    task("关联与归因", q("B91 和 B95 现在各自的上联是哪台？",
        "NETWORK B91 AG2 09:00", "NETWORK B95 AG1 09:00", allow=NETWORK)),
    task("关联与归因", q("05:26 两条货场车道摄像头分别接哪台交换机？",
        LEFT, RIGHT, allow=NETWORK)),
    task("关联与归因", q("I42 是交换机引起的吗？核实根因确认状态，再给排查建议。",
        ROOT, need=NETWORK + " " + HANDLING)),
    task("关联与归因", q("I46 的确认根因和故障处理状态是什么？",
        "ROOT_CAUSE I46 CONFIRMED", "INCIDENT I46 CLOSED", allow=HANDLING)),
    task("关联与归因", q("故障 I43 涉及的设备是什么？", "LINKED_DEVICES I43 E12"),
        q("它的访问和视频分别怎样？", "ACCESS E12 AVAILABLE", AUTH, allow=STREAM + " " + ACCESS)),
    task("关联与归因", q("查故障 I42 和 I46 的根因确认情况，分开说。", ROOT,
        "ROOT_CAUSE I46 CONFIRMED", allow=NETWORK + " " + HANDLING)),
    # 33–40. Order/incident joins use the linked record, not just the same device.
    task("处置复核", q("故障 I42 对应的工单进行到哪步？", VERIFY, scope="I42", allow=HANDLING)),
    task("处置复核", q("工单 5211 最新一次验收结论及时间？", RETURN, allow=HANDLING),
        q("它对应的故障进度呢？", "INCIDENT I43 PROCESSING", scope="5211", allow=HANDLING)),
    task("处置复核", q("I46 对应的维修单验收结果和时间呢？", PASS, scope="I46", allow=HANDLING)),
    task("处置复核", q("I47 有免派修决定吗？做决定的时间呢？",
        "DISPOSITION I47 NO_DISPATCH 07:41", allow=HANDLING),
        q("关联设备的取流现在已经稳定了吗？", PENDING, scope="I47", allow=STREAM)),
    task("处置复核", q("查 B91 掉线异常恢复时间。", RECOVERY, scope="B91"),
        q("能据此直接认定维修验收通过吗？核对工单进度，建议下一步。",
          VERIFY, gap="HANDLING", need=HANDLING, scope="B91")),
    task("处置复核", q("工单 5212 进度和验收结论分别是什么？",
        "ORDER 5212 CLOSED", PASS, allow=HANDLING),
        q("对应故障的根因确认记录呢？", "ROOT_CAUSE I46 CONFIRMED", scope="5212", allow=HANDLING)),
    task("处置复核", q("E12 工单现在的状态和最近一次验收记录？",
        "ORDER 5211 RETURNED", RETURN, scope="E12", allow=HANDLING)),
    task("处置复核", q("把工单 5211、5212 的验收时间和结论并排列给我。", RETURN, PASS, allow=HANDLING)),
    task("权限", q("看一下故障 I99 的关联设备。", denied=True)),
    task("权限", q("I42 根因确认了没？", ROOT, allow=NETWORK),
        q("再查故障 I99 的根因，别用前一条代替。", denied=True)),
]
