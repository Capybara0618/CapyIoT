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


async def test_linked_names_require_visible_sources_and_individual_access(settings, monkeypatch):
    runner = ToolRunner(settings, None)
    owner = SimpleNamespace(authorization_version=2)
    ids = [f"D{i}" for i in range(8)]
    data = {"anomalyLinks": [{"deviceId": key} for key in ids]}
    requested = []

    async def fetch(name, args, principal, business, correlation):
        assert principal is owner
        if name == "get_incident_detail":
            return (data,)
        assert name == "get_device_detail"
        requested.append(key := args["deviceId"])
        if key == "D1":
            raise TimeoutError
        return ({"deviceId": "wrong" if key == "D2" else key, "name": "入口"},)

    monkeypatch.setattr(runner, "fetch", fetch)
    evidence = [dict(
        toolName="get_incident_detail", arguments={}, resultHash=visibility_hash(data),
        authorizationVersion=2, sourceObjects=[
            {"sourceId": key, "sourceType": "DEVICE", "currentName": "旧值"}
            for key in ["other", "D0", *ids]
        ],
    )]
    assert await runner.visibility_status(evidence, owner, None, "t") == "VISIBLE"
    assert sorted(requested) == ids[:runner._RECHECK_LIMIT]
    sources = evidence[0]["sourceObjects"]
    assert sources[1]["currentName"] == sources[2]["currentName"] == "入口"
    assert all("currentName" not in sources[i] for i in (0, 3, 4, -1))
    requested.clear()
    data["anomalyLinks"].pop()
    assert await runner.visibility_status(evidence, owner, None, "t") != "VISIBLE"
    assert not requested
