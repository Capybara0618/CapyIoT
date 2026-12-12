from model_fixture import current_exchange


def test_operator_hints_are_not_new_questions_or_part_of_previous_turns():
    history = [
        {"role": "user", "content": "draft-fixture"},
        {"role": "tool", "content": '{"toolName":"old"}'},
        {"role": "assistant", "content": "old answer"},
    ]
    turn = [
        {"role": "user", "content": "current question"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "query"}]},
        {"role": "tool", "content": '{"toolName":"new"}'},
        {"role": "user", "content": "only a request-scoped instruction"},
    ]
    assert current_exchange(history + turn) == ("current question", [{"toolName": "new"}])
