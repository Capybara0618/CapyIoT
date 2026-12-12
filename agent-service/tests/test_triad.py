from collections import Counter

from triad_cases import TASKS, at, q
from triad_eval import grade

from app.investigation import ACTIONS, EvidenceBook, Finding


def test_frozen_set_has_five_categories_and_permission_separately():
    counts = Counter(label for label, _ in TASKS)
    assert counts.pop("权限") == 2
    assert sorted(counts.values()) == [8] * 5
    assert all(1 <= len(turns) <= 2 for _, turns in TASKS)


def test_only_released_scoped_claims_and_appropriate_actions_count():
    book = EvidenceBook()
    key = Finding(kind="NETWORK", subjectId="A", value="S", evidenceId="e", at=at("01:01"))
    book.entries[key] = ("link", False, [])
    answer = dict(facts=[dict(statement="link", evidenceIds=["e"])],
                  inferences=[], recommendations=[], unknowns=[])
    _, rubric = q("check", "NETWORK A S 01:01", need="REVIEW_TOPOLOGY")
    assert grade(answer, book, [], rubric, "VISIBLE")["failures"] == ["missing-next-step"]
    answer["recommendations"] = [ACTIONS["REVIEW_TOPOLOGY"]]
    assert grade(answer, book, [], rubric, "VISIBLE")["requirementsCovered"]
    assert not grade(answer, book, [], rubric, "NO_EVIDENCE")["requirementsCovered"]
    answer["recommendations"].append(ACTIONS["REVIEW_DRAFT"])
    assert not grade(answer, book, [], rubric, "VISIBLE")["requirementsCovered"]
    answer["facts"][0]["evidenceIds"] = ["other"]
    assert "uncited" in grade(answer, book, [], rubric, "VISIBLE")["failures"]
    answer["facts"][0]["evidenceIds"] = ["e"]
    rubric["facts"] = ["NETWORK A S 01:02"]
    assert "wrong-value-or-time" in grade(answer, book, [], rubric, "VISIBLE")["failures"]
    rubric["facts"] = ["NETWORK B S 01:01"]
    assert "wrong-subject" in grade(answer, book, [], rubric, "VISIBLE")["failures"]
