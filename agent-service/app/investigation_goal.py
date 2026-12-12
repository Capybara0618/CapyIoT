"""Resolve non-factual objectives. A goal never grants access or creates a finding."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.investigation import GAPS

_DIMENSIONS = {
    "STREAM": r"取流|视频流?|画面|码流|媒体|RTP|RTSP",
    "ACCESS": r"访问|登录|设备鉴权|认证",
    "CONNECTIVITY": r"连通|连接|在线|离线|掉线",
    "MONITORING": r"监测|采集|停报|心跳",
    "NETWORK": r"网络|上联|上游|交换机|拓扑",
    "POWER": r"供电|PoE",
    "ACCEPTANCE": r"验收",
    "ORDER": r"工单|派修|维修单",
}
_CLOCK = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?(?![\d:])")
_SHIFT = re.compile(
    r"(?P<direction>往前推|往后推|向前推|向后推|提前|推迟|上|下)?"
    r"(?P<amount>\d{1,4}|半|[零一二两三四五六七八九十]{1,3})"
    r"(?P<unit>小时|钟头|分钟|刻钟|秒钟?|天)(?P<suffix>之?[前后])?"
)
_UNITS = {"小时": 3600, "钟头": 3600, "分钟": 60, "刻钟": 900, "秒": 1, "秒钟": 1, "天": 86400}


def normalized(text):
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"|`[^`]*`', "", text)


def _number(token):
    if token == "半":
        return 0.5
    if token.isdecimal():
        return int(token)
    digits = "零一二三四五六七八九"
    token = token.replace("两", "二")
    if token in digits and len(token) == 1:
        return digits.index(token)
    if token.count("十") == 1:
        hi, lo = token.split("十")
        if len(hi) <= 1 and len(lo) <= 1:
            return 10 * (digits.index(hi) if hi else 1) + (digits.index(lo) if lo else 0)
    return None


def relative_instant(question, now, anchors):
    """Only resolve a single point. Dates, time ranges and ambiguity stay explicit."""
    text = re.sub(r"\s+", "", normalized(question))
    shifts = list(_SHIFT.finditer(text))
    if len(shifts) != 1 or re.search(r"过去|近几|最近|以来|范围|时段|之间|以内|[至到今昨明]天", text):
        return None
    change = shifts[0]
    prefix, amount, unit, suffix = change.groups()
    n = _number(amount)
    if not (prefix or suffix) or not n or n * _UNITS[unit] > 31 * 86400:
        return None
    direction = -1 if prefix in {"往前推", "向前推", "提前", "上"} or (
        suffix and suffix.endswith("前")
    ) else 1
    relative_to_prior = bool(prefix or direction > 0 or re.search(
        r"那(?:个?时|次|一刻)|当时|当刻|前次|上次|刚才|刚查|事件|发生|离线|恢复", text[:change.start()]
    ))
    if _CLOCK.search(re.sub(r"(?:现在|当前)(?:是|时间为)[^。]*。", "", text)):
        return None
    if relative_to_prior:
        if len(anchors) != 1:
            return None
        now = datetime.fromisoformat(next(iter(anchors)))
    try:
        result = now + direction * timedelta(seconds=n * _UNITS[unit])
        return result.astimezone(UTC).isoformat().replace("+00:00", "Z")
    except OverflowError:
        return None


def pending_goal(turn, hint):
    """Only after a visible candidate request. No prior prose or draft intent is replayed."""
    if GAPS["AMBIGUOUS"] not in turn["answer"].get("unknowns", []):
        return None
    devices = tuple(item["deviceId"] for item in hint["displayOrder"] if "deviceId" in item)
    if len(set(devices)) < 2:
        return None
    question = normalized(turn.get("question", ""))
    fields = tuple(k for k, pattern in _DIMENSIONS.items() if re.search(pattern, question, re.I))
    if not fields:
        return None
    clocks = _CLOCK.findall(re.sub(r"(?:现在|当前)(?:是|时间为)[^。]*。", "", question))
    clock = None
    if len(clocks) == 1:
        hh, mm, ss = clocks[0]
        clock = f"{int(hh):02}:{mm}:{ss or '00'}"
    return PendingGoal(fields, devices, clock)


@dataclass(frozen=True)
class PendingGoal:
    fields: tuple[str, ...]
    devices: tuple[str, ...]
    clock: str | None

    def active(self, text):
        return not re.search(r"取消|不查|不用查|不再|先别|算了|改(?:为|看|查|问)|换个问题|只(?:查|看|问)", text)

    def reminder(self):
        fields = "、".join(self.fields)
        when = f"先前指定的钟点 {self.clock}，本轮明确纠正优先。" if self.clock else ""
        return (
            f"上一轮待定位后核实的项目为 {fields}。{when}"
            "若本轮在澄清候选设备，定位后重新核实原项目和追加问题，一并选择直接证据。"
            "若改问无关对象，不沿用原项目。"
        )
