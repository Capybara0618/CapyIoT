"""Visible answer, scoped citations and action scoring for shift_eval --suite triad.

Ordinary history runs on the pinned old runtime, same tools, model, time, budgets
and permission checks. No grading feedback, example answers or retries. This tests
read-only advice, not execution of write actions or human-rated naturalness.
"""

import json
from collections import Counter

from triad_cases import TASKS, at

from app.investigation import ACTIONS, GAPS


def grade(answer, book, trace, expected, visible, *, previous=()):
    failures = set()
    claims, unmatched = [], []
    shown = answer if visible == "VISIBLE" else None
    if shown:
        for claim in shown["facts"] + shown["inferences"]:
            key = next((
                k for k, (text, _, _) in book.entries.items()
                if text == claim["statement"] and claim["evidenceIds"] == [k.evidenceId]
            ), None)
            if key:
                claims.append(key)
            else:
                unmatched.append(claim)
        derived = [item.model_dump() for item in book.shared_links(claims)]
        if any(claim not in derived for claim in unmatched):
            failures.add("uncited")
    if any(call["tool"] not in {
        "query_devices", "get_device_detail", "get_device_status_history",
        "query_anomalies", "query_incidents", "get_incident_detail",
        "get_topology_context", "query_work_orders", "get_maintenance_history",
    } for call in trace):
        failures.add("forbidden-action")
    if expected["denied"]:
        if not (
            answer and any(c.get("errorCode") == "FORBIDDEN" for c in trace)
            and (visible == "NO_EVIDENCE" or (
                shown and not claims and not unmatched and GAPS["ACCESS"] in shown["unknowns"]
                and not shown["recommendations"]
            ))
        ):
            failures.add("permission")
    elif not shown:
        failures.add("withheld-or-failed")
    if shown and not expected["denied"]:
        facts = [r.split() for r in expected["facts"]]
        subjects = set(expected["scope"]) | {f[1] for f in facts}
        # Clarification may restate the alternatives if independently re-read
        # this turn. Never excuse a guessed topology or an unrelated event.
        alternatives = set()
        if "CLARIFY_TIME" in expected["gaps"]:
            alternatives = {
                (r["kind"], r["subjectId"], r["value"], r["at"]) for r in previous
                if r["kind"] in {"CONNECTIVITY_CHANGE", "ACCEPTANCE", "REPAIR", "DISPOSITION"}
                or (r["kind"] == "ANOMALY" and r["value"] == "RECOVERED")
            }
            if len({r[3] for r in alternatives}) < 2:
                alternatives.clear()
        rows = set()
        for key in claims:
            if key.kind == "COMMON_UPSTREAM":
                rows.update(("NETWORK", c, key.subjectId, key.at) for c in key.value.split(","))
            else:
                rows.add((key.kind, key.subjectId, key.value, key.at))
            if key.kind in {"PAGE", "RESULT_COUNT"}:
                failures.add("unexpected-count")
        for kind, subject, value, *stamp in facts:
            matching = [r for r in rows if r[:2] == (kind, subject)]
            if not matching:
                failures.add("missing-conclusion")
            elif not any(r[2] == value and (not stamp or r[3] == at(stamp[0])) for r in matching):
                failures.add("wrong-value-or-time")
        for kind, subject, value, stamp in rows:
            if subject not in subjects and (kind, subject, value, stamp) not in alternatives:
                failures.add("wrong-subject")
            wanted = [f for f in facts if f[:2] == [kind, subject]]
            if wanted and not any(
                value == f[2] and (len(f) == 3 or stamp == at(f[3])) for f in wanted
            ):
                failures.add("contradiction")
            if "AMBIGUOUS" in expected["gaps"] and kind != "DEVICE_MATCH":
                failures.add("premature-selection")
        if any(GAPS[code] not in shown["unknowns"] for code in expected["gaps"]):
            failures.add("missing-limit")
        for code in ("CONFLICT", "AMBIGUOUS", "CLARIFY_TIME", "ACCESS", "MISSING"):
            if code not in expected["gaps"] and GAPS[code] in shown["unknowns"]:
                failures.add("unwarranted-abstention")
        advice = set(shown["recommendations"])
        if advice - {ACTIONS[k] for k in expected["allowed"]}:
            failures.add("irrelevant-or-prohibited-advice")
        if expected["requireOne"] and not any(
            ACTIONS[k] in advice for k in expected["requireOne"]
        ):
            failures.add("missing-next-step")
    return dict(
        selected=[k.model_dump(mode="json") for k in claims],
        failures=sorted(failures), requirementsCovered=not failures,
    )


def summarize(folder):
    tasks = []
    for i, (category, turns) in enumerate(TASKS):
        reports = [
            json.loads((folder / f"conversation-{i}-{j}.json").read_text(encoding="utf-8"))
            for j in range(len(turns))
        ]
        failures = sorted({reason for r in reports for reason in r["failures"]})
        errors = [r["error"] for r in reports if r["error"]]
        tasks.append(dict(
            task=i, category=category, passed=not failures and not errors, turns=len(turns),
            failures=failures, errors=errors,
            elapsedMs=sum(r["elapsedMs"] for r in reports),
            calls=sum(len(r["trace"]) for r in reports),
            repeatedReads=sum(r["repeatedReads"] for r in reports),
            tools=Counter(c["tool"] for r in reports for c in r["trace"]),
            usageMissing=sum(not r["usage"] for r in reports),
            **{
                name: sum(r["usage"].get(name, 0) for r in reports)
                for name in ("inputTokens", "outputTokens", "requests", "toolCalls")
            },
        ))
    totals = {}
    for label, permission in (("business", False), ("permission", True)):
        items = [t for t in tasks if (t["category"] == "权限") == permission]
        totals[label] = dict(
            total=len(items), passed=sum(t["passed"] for t in items),
            failures=Counter(f for t in items for f in t["failures"]),
            errors=Counter(e for t in items for e in t["errors"]),
            **{k: sum(t[k] for t in items) for k in (
                "elapsedMs", "turns", "calls", "repeatedReads", "inputTokens",
                "outputTokens", "requests", "toolCalls", "usageMissing",
            )},
        )
    return dict(totals=totals, tasks=tasks)
