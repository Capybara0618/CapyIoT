import json
from types import SimpleNamespace

from duty_cases import TASKS
from shift_eval import measure, plain_history, summarize

from app.investigation import GAPS


def test_success_requires_every_turn_and_counts_missing_access_separately(tmp_path):
    assert len(TASKS) == 42
    for i, (_, turns) in enumerate(TASKS):
        assert 1 <= len(turns) <= 2
        for j, (_, rubric) in enumerate(turns):
            assert rubric
            row = dict(
                required=rubric,
                turn=j,
                requirementsCovered=i != 0 or j != 0,
                trace=[],
                error=None,
                elapsedMs=123,
            )
            (tmp_path / f"conversation-{i}-{j}.json").write_text(json.dumps(row), encoding="utf-8")
    results = summarize(tmp_path)
    assert not results[0]["passed"] and results[0]["failedTurns"] == [0]
    assert sum(x["permission"] for x in results) == 2
    assert sum(x["passed"] for x in results) == len(results) - 1


def test_no_history_bypasses_visibility_or_leaks_citation_ids():
    store = SimpleNamespace(
        messages=[
            {"content": "查故障"},
            {
                "role": "ASSISTANT",
                "content": json.dumps(
                    {"facts": [{"statement": "例子", "evidenceIds": ["internal-key"]}]}
                ),
            },
        ]
    )
    limits = SimpleNamespace(max_context_chars=1000)
    assert not plain_history([], store, limits)
    pair = plain_history([1], store, limits)
    assert "internal-key" not in pair[1].parts[0].content
    assert "例子" in pair[1].parts[0].content


def test_recording_limit_and_denied_scope_are_different_requirements():
    book = SimpleNamespace(entries={})
    out = dict(facts=[], inferences=[], unknowns=[GAPS["RECORDING"]])
    assert measure(out, book, [], ["!RECORDING"], "VISIBLE")["requirementsCovered"]
    assert not measure(out, book, [], ["!PLAYBACK"], "VISIBLE")["requirementsCovered"]
    assert not measure(out, book, [], ["!FORBIDDEN"], "NO_EVIDENCE")["requirementsCovered"]
