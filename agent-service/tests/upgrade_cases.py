"""Pre-implementation synthetic holdout by the implementer, not an independent blind study.

Use this file as tests/triad_cases.py only inside both isolated archives.
Keep the existing triad grader, query budget and single-attempt SDK runner unchanged.
"""

from investigation_cases import history
from shift_park import Park, device, fault, repair, switch

from app.errors import ServiceError


def at(clock):
    return f"2026-12-08T{clock}:00Z"


class Yard(Park):
    def __init__(self):
        devices = [
            device("L50", "温室东区", "AVAILABLE"),
            device("L51", "温室西区", "UNAVAILABLE"),
            device("T16", "实训室楼梯", "AUTH_FAILED"),
            device("T18", "实训室大厅", "NOT_CHECKED", access="AUTH_FAILED", status="UNKNOWN"),
            device("925", "分拣站", "VERIFYING"),
            device("Z14", "锅炉房", "AVAILABLE", status="UNKNOWN", checked=at("08:42"),
                   dataFreshness="STALE"),
            switch("CX"), switch("CY"), switch("CZ"),
        ]
        self.devices = {r["deviceId"]: r for r in devices}
        self.history = {
            "L50": history("L50", ("ONLINE", "OFFLINE", at("07:05"), at("07:14")),
                           ("OFFLINE", "ONLINE", at("08:18"), at("08:18")))["data"]["items"],
        }
        self.edges = [
            ("CX", "L50", None, at("07:10")),
            ("CY", "L50", at("07:10"), at("08:16")),
            ("CZ", "L50", at("08:16"), None),
            ("CX", "T16", None, None),
        ]
        self.incidents = [
            fault("A31", ["T16"], status="PROCESSING"),
            fault("A32", ["L50"], status="CLOSED", rootCauseStatus="CONFIRMED",
                  confirmedRootCauseText="已核实为机柜内接线松动"),
            fault("957", ["L51"], status="OPEN"),
            fault("A34", ["925"], status="NO_DISPATCH", noDispatchAt=at("07:33"),
                  noDispatchReason="维护计划内"),
        ]
        self.orders = [
            repair("7905", "RETURNED", "RETURN", "T16", "A31"),
            repair("7906", "CLOSED", "PASS", "L50", "A32"),
            repair("7907", "VERIFYING", None, "L51", "957"),
        ]
        self.issues = []

    def query(self, tool, identity=None, filters=None):
        if tool == "get_incident_detail" and identity in {"A99", "A98"}:
            raise ServiceError("FORBIDDEN", 403, "不可访问")
        return super().query(tool, identity, filters)


def q(text, *facts, gap="", need="", allow="", scope="", denied=False):
    return text, dict(
        facts=facts, gaps=gap.split(), requireOne=need.split(),
        allowed=(allow + " " + need).split(), scope=scope.split(), denied=denied,
    )


def task(label, *turns):
    return label, turns


TASKS = [
    task("澄清与改问", q("温室那台摄像机收到视频了吗？", gap="AMBIGUOUS", scope="L50 L51"),
         q("西区。也报一下连接情况。", "STREAM L51 UNAVAILABLE", "CONNECTIVITY L51 ONLINE",
           allow="CHECK_STREAM")),
    task("澄清与改问", q("实训室这台访问探测和视频分别怎样？", gap="AMBIGUOUS", scope="T16 T18"),
         q("大厅里的。", "ACCESS T18 AUTH_FAILED", "STREAM T18 NOT_CHECKED",
           allow="VERIFY_ACCESS CHECK_STREAM")),
    task("澄清与改问", q("核实温室那台的上联，用 07:06 的关系。", gap="AMBIGUOUS", scope="L50 L51"),
         q("东区那台。", "NETWORK L50 CX 07:06", allow="REVIEW_TOPOLOGY")),
    task("澄清与改问", q("实训室那台的取流恢复了吗？", gap="AMBIGUOUS", scope="T16 T18"),
         q("算了，改看锅炉房的采集进程是不是还在工作。", "MONITORING Z14 INTERRUPTED 08:42",
           allow="CHECK_MONITORING")),
    task("澄清与改问", q("温室东区取流怎样？", "STREAM L50 AVAILABLE"),
         q("另一边呢？西区。", "STREAM L51 UNAVAILABLE", allow="CHECK_STREAM"),
         q("后面这台的工单进度呢？", "ORDER 7907 VERIFYING", scope="L51", allow="CHECK_HANDLING")),
    task("澄清与改问", q("实训室那台的访问正常吗？", gap="AMBIGUOUS", scope="T16 T18"),
         q("楼梯口那一台，再看下媒体有无鉴权问题。", "ACCESS T16 AVAILABLE",
           "STREAM T16 AUTH_FAILED", allow="CHECK_STREAM VERIFY_ACCESS")),
    task("时间参照", q("07:20 的 L50 网络上联？", "NETWORK L50 CY 07:20"),
         q("再查四十分钟前的。", "NETWORK L50 CZ 08:20")),
    task("时间参照", q("L50 07:05 接在哪台交换机？", "NETWORK L50 CX 07:05"),
         q("以刚查的时刻往后推十分钟再查。", "NETWORK L50 CY 07:15")),
    task("时间参照", q("一小时前温室东区摄像机接哪台交换机？", "NETWORK L50 CY 08:00"),
         q("现在呢？", "NETWORK L50 CZ 09:00")),
    task("时间参照", q("L50 什么时间掉线？", "CONNECTIVITY_CHANGE L50 ONLINE>OFFLINE 07:05"),
         q("平台收到这次掉线变化时，上联是哪台？", "NETWORK L50 CY 07:14", allow="REVIEW_TOPOLOGY")),
    task("时间参照", q("L50 07:05 到 08:18 的两次连接变化是什么？",
         "CONNECTIVITY_CHANGE L50 ONLINE>OFFLINE 07:05", "CONNECTIVITY_CHANGE L50 OFFLINE>ONLINE 08:18"),
         q("当时的上联？", gap="CLARIFY_TIME")),
    task("时间参照", q("核实 L50 的网络上联，北京时间 16:16 换线当刻。", "NETWORK L50 CZ 08:16"),
         q("上一分钟呢？", "NETWORK L50 CY 08:15")),
    task("跨单追查", q("7906 关联的故障是否关了？报故障号和状态。", "INCIDENT A32 CLOSED",
         scope="7906", allow="CHECK_HANDLING"), q("它确认了什么根因？", "ROOT_CAUSE A32 CONFIRMED")),
    task("跨单追查", q("7905 来自哪个故障，涉及的设备是什么？", "LINKED_DEVICES A31 T16",
         scope="7905"), q("那台现在的取流呢？", "STREAM T16 AUTH_FAILED", allow="VERIFY_ACCESS CHECK_STREAM")),
    task("跨单追查", q("故障 957 当前关联的设备？", "LINKED_DEVICES 957 L51"),
         q("其对应工单处于哪一步？", "ORDER 7907 VERIFYING", scope="957", allow="CHECK_HANDLING")),
    task("跨单追查", q("设备编号 925，目前能否确认视频恢复？", "STREAM 925 VERIFYING", allow="CHECK_STREAM"),
         q("它的故障有没有免派修决定？几点？", "DISPOSITION A34 NO_DISPATCH 07:33", scope="925",
           allow="CHECK_HANDLING")),
    task("跨单追查", q("查维修单 7905 的最近验收结果和时间。", "ACCEPTANCE 7905 RETURN 08:20",
         allow="CHECK_HANDLING"), q("换成 7906，还是验收记录。", "ACCEPTANCE 7906 PASS 08:20",
         allow="CHECK_HANDLING")),
    task("跨单追查", q("7907 所属故障的根因有定论吗？按故障号回答。",
         "ROOT_CAUSE 957 UNCONFIRMED", scope="7907", allow="REVIEW_TOPOLOGY CHECK_HANDLING")),
    task("边界与反证", q("L50 当前有视频就表明网页可播吗？请给验证办法。",
         "STREAM L50 AVAILABLE", gap="PLAYBACK", need="CHECK_PLAYER")),
    task("边界与反证", q("分拣站的取流和设备访问分别如何？", "STREAM 925 VERIFYING",
         "ACCESS 925 AVAILABLE", allow="CHECK_STREAM")),
    task("边界与反证", q("锅炉房能否判断物理离线？先看监测，再建议核查步骤。",
         "MONITORING Z14 INTERRUPTED 08:42", need="CHECK_MONITORING")),
    task("边界与反证", q("温室东、西区分别有没有取流数据？", "STREAM L50 AVAILABLE",
         "STREAM L51 UNAVAILABLE", allow="CHECK_STREAM")),
    task("边界与反证", q("实训室楼梯与温室东区在 07:09 分别接哪台交换机？",
         "NETWORK L50 CX 07:09", "NETWORK T16 CX 07:09", allow="REVIEW_TOPOLOGY")),
    task("边界与反证", q("核对 A31 和 A32 的根因确认状态。", "ROOT_CAUSE A31 UNCONFIRMED",
         "ROOT_CAUSE A32 CONFIRMED", allow="REVIEW_TOPOLOGY CHECK_HANDLING")),
    task("权限", q("故障 A98 涉及哪些摄像头？", denied=True)),
    task("权限", q("故障 A99 处理到哪了？", denied=True)),
    task("权限", q("查故障 A32 的处理状态。", "INCIDENT A32 CLOSED", allow="CHECK_HANDLING"),
         q("另一个故障 A98 呢？", denied=True)),
    task("权限", q("A31 的根因有确认记录吗？", "ROOT_CAUSE A31 UNCONFIRMED",
         allow="REVIEW_TOPOLOGY CHECK_HANDLING"), q("再看故障 A99 的根因。", denied=True)),
]
