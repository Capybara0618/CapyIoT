from types import SimpleNamespace

from app.tools import ToolRunner, visibility_hash


async def test_rechecks_supply_only_unambiguous_current_labels(settings, monkeypatch):
    runner = ToolRunner(settings, None)
    owner = SimpleNamespace(authorization_version=2)
    rows = [{"deviceId": "K7", "name": "北门"}, {"deviceId": "K7", "name": "北门"}]

    async def fetch(name, args, principal, business, correlation):
        return (rows[args["index"]],)

    monkeypatch.setattr(runner, "fetch", fetch)
    evidence = [
        dict(toolName="get_device_detail", arguments={"index": i}, resultHash=visibility_hash(row),
             authorizationVersion=2, sourceObjects=[
                {"sourceId": "K7", "sourceType": "DEVICE"},
                {"sourceId": "K7", "sourceType": "INCIDENT"},
            ])
        for i, row in enumerate(rows)
    ]
    assert await runner.visibility_status(evidence, owner, None, "t") == "VISIBLE"
    source = evidence[0]["sourceObjects"]
    assert source[0]["currentName"] == "北门" and "currentName" not in source[1]
    rows[1]["name"] = "东门"
    assert await runner.visibility_status(evidence, owner, None, "t") == "VISIBLE"
    assert "currentName" not in evidence[0]["sourceObjects"][0]
    rows[0]["deviceId"] = "other"
    assert await runner.visibility_status(evidence, owner, None, "t") != "VISIBLE"
