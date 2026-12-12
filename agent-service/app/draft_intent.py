"""A conservative gate for advertising the proposal tool, never for executing orders."""

import re
import unicodedata

_QUOTED = re.compile(r'“[^”]*”|「[^」]*」|‘[^’]*’|"[^"]*"|`[^`]*`')
_PROPOSAL = re.compile(
    r"(?:准备|生成|起草|拟定|拟一份|草拟|新建|创建|开具|开一?个|开一?张|建立|填写)"
    r".{0,48}?(?:工单|派修单|维修单|草稿)"
    r"|(?:安排|发起|申请)(?:现场)?(?:维修|报修|派修)"
    r"|(?:请|帮我|麻烦|立即|直接|现在).{0,40}?(?:派修|报修|开单|建单|开工单)$"
    r"|^(?:派修|报修|开单|建单|开工单)$"
)
_UNCERTAIN = re.compile(
    r"是否|需不需要|要不要|可否|能否|可以吗|请问|如何|怎么|为何|为什么|有没有|已经|"
    r"吗|么|如果|假如|若|一旦|示例|举例|引用|复述|翻译|解释|建议|[?？]"
)
_DENIED = re.compile(r"不|勿|别|无需|禁止|暂缓|取消|停止|只查|只读|仅查询|仅核查|拒绝")


def requested_proposal(content: str) -> bool:
    """Only the current user message may opt in. Ambiguous requests remain read-only."""
    text = _QUOTED.sub("", unicodedata.normalize("NFKC", content))
    positive = False
    for sentence in re.split(r"[。！!\n;]", text):
        if _UNCERTAIN.search(sentence):
            continue
        for clause in sentence.split(","):
            clause = clause.strip()
            if _DENIED.search(clause):
                # Forbidding formal creation is compatible with asking for a draft.
                if "正式" not in clause and re.search(r"草稿|拟单|派修|报修|工单|维修|开单|建单", clause):
                    return False
                continue
            if _PROPOSAL.search(clause):
                positive = True
    return positive
