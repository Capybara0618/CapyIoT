"""MCP protocol, actual stdio transport and Agent integration; no real model/DB."""

import asyncio
import json
import subprocess
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import jwt
import pytest
from mcp import types
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import ValidationError
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel
from test_tools import CASES, DEVICE, ToolRepository, page, principal

from app.agent import AgentDeps, OpsAgent
from app.business_client import BusinessApiClient, Principal
from app.config import QueryMCPSettings
from app.errors import ServiceError
from app.mcp_client import QueryMCPClient, connect_query_mcp, server_parameters
from app.mcp_contract import CORRELATION_META, TOKEN_META, QueryReply
from app.mcp_server import create_server
from app.tools import ToolRunner


class Auth:
    def __init__(self):
        self.calls = []
        self.denied = False

    async def authenticate(self, token, correlation):
        self.calls.append((token, correlation))
        if self.denied or token not in {"private-token", "other-token"}:
            raise ServiceError("UNAUTHENTICATED", 401, "private-diagnostic")
        actor = principal()
        if token == "other-token":
            return Principal("other-user", "other-session", 2, actor.permissions, token)
        return actor


def metadata(token="private-token", correlation="trace-one"):
    return {TOKEN_META: token, CORRELATION_META: correlation}


@pytest.mark.parametrize("name", list(CASES))
async def test_mcp_contract_and_typed_projections_for_all_read_tools(settings, name):
    arguments, data = CASES[name]
    requests = []

    def respond(request):
        requests.append(request)
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer private-token"
        return httpx.Response(
            200,
            json={
                "code": "OK",
                "data": {
                    **data,
                    "deviceSecret": "NEVER-EXPOSE",
                    "payload": {"password": "NEVER-EXPOSE"},
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        auth = Auth()
        business = BusinessApiClient(http, settings)
        server = create_server(settings, auth, business)
        async with create_connected_server_and_client_session(server) as session:
            gateway = QueryMCPClient(session, settings)
            await gateway.validate_catalog()
            catalog = await session.list_tools()
            assert len(catalog.tools) == 9
            for tool in catalog.tools:
                assert tool.annotations.readOnlyHint is True
                assert tool.annotations.destructiveHint is False
                assert tool.outputSchema
                assert "token" not in json.dumps(tool.inputSchema).lower()
                assert tool.name not in {
                    "prepare_work_order",
                    "create_work_order",
                    "close_incident",
                }
            result = await session.call_tool(name, arguments, meta=metadata())
            assert not result.isError
            reply = QueryReply.model_validate(result.structuredContent)
            assert reply.userId == "user-one" and reply.authorizationVersion == 1
            assert "NEVER-EXPOSE" not in result.model_dump_json()
            assert len(requests) == 1 and auth.calls == [("private-token", "trace-one")]


async def test_missing_auth_forged_arguments_and_unknown_write_tools_fail_closed(settings):
    class NoBusiness:
        async def read(self, *args, **kwargs):
            raise AssertionError("A rejected request must not query business data")

    server = create_server(settings, Auth(), NoBusiness())
    async with create_connected_server_and_client_session(server) as session:
        cases = [
            ("query_devices", {}, None, "UNAUTHENTICATED"),
            ("query_devices", {"userId": "admin"}, metadata(), "INVALID_ARGUMENT_OR_RESPONSE"),
            (
                "query_devices",
                {"url": "https://attacker.invalid"},
                metadata(),
                "INVALID_ARGUMENT_OR_RESPONSE",
            ),
            ("query_devices", {"size": 5000}, metadata(), "INVALID_ARGUMENT_OR_RESPONSE"),
            ("query_devices", {}, metadata(correlation="bad\ntrace"), "INVALID_ARGUMENT"),
            ("create_work_order", {}, metadata(), "TOOL_NOT_ALLOWED"),
            ("prepare_work_order", {}, metadata(), "TOOL_NOT_ALLOWED"),
            ("close_incident", {}, metadata(), "TOOL_NOT_ALLOWED"),
        ]
        for name, arguments, meta, code in cases:
            result = await session.call_tool(name, arguments, meta=meta)
            assert result.isError and result.structuredContent["code"] == code
            assert "private-diagnostic" not in result.model_dump_json()


async def test_each_call_rechecks_identity_and_concurrent_users_do_not_share_context(settings):
    class ScopedBusiness:
        async def read(self, name, actor, correlation, **kwargs):
            await asyncio.sleep(0)
            return page({**DEVICE, "deviceId": actor.user_id})

    auth = Auth()
    async with create_connected_server_and_client_session(
        create_server(settings, auth, ScopedBusiness())
    ) as session:
        first, second = await asyncio.gather(
            session.call_tool("query_devices", {}, meta=metadata()),
            session.call_tool("query_devices", {}, meta=metadata("other-token", "trace-two")),
        )
        assert first.structuredContent["data"]["items"][0]["deviceId"] == "user-one"
        assert second.structuredContent["data"]["items"][0]["deviceId"] == "other-user"
        auth.denied = True
        revoked = await session.call_tool("query_devices", {}, meta=metadata())
        assert revoked.isError and revoked.structuredContent["status"] == 401
        assert len(auth.calls) == 3


async def test_upstream_failure_and_timeout_are_errors_not_empty_success(settings):
    class FailedBusiness:
        async def read(self, *args, **kwargs):
            raise RuntimeError("secret-password-and-token")

    async with create_connected_server_and_client_session(
        create_server(settings, Auth(), FailedBusiness())
    ) as session:
        result = await session.call_tool("query_devices", {}, meta=metadata())
        assert result.isError and result.structuredContent["status"] == 503
        assert "secret-password" not in result.model_dump_json()

    class SlowBusiness:
        async def read(self, *args, **kwargs):
            await asyncio.sleep(1)

    config = settings.model_copy(update={"tool_timeout_seconds": 0.02})
    async with create_connected_server_and_client_session(
        create_server(config, Auth(), SlowBusiness())
    ) as session:
        result = await session.call_tool("query_devices", {}, meta=metadata())
        assert result.isError and result.structuredContent["code"] == "TOOL_TIMEOUT"


async def test_agent_really_uses_mcp_and_keeps_evidence_budget_and_revalidation(settings):
    class Business:
        def __init__(self):
            self.id = "ipc-one"

        async def read(self, *args, **kwargs):
            return page({**DEVICE, "deviceId": self.id})

    business = Business()
    auth, repo = Auth(), ToolRepository()
    events = []

    async def emit(event, data):
        events.append(event)

    def model(messages, info):
        results = [
            part.content
            for message in messages
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        if not results:
            return ModelResponse(parts=[ToolCallPart("query_devices", {})])
        evidence_id = results[-1]["evidenceReferences"][0]["evidenceId"]
        return ModelResponse(
            parts=[
                ToolCallPart(
                    info.output_tools[0].name,
                    {
                        "findings": [
                            {
                                **results[-1]["evidenceReferences"][0]["observations"][0],
                                "evidenceId": evidence_id,
                            }
                        ],
                        "actions": [],
                        "gaps": [],
                    },
                )
            ]
        )

    async with create_connected_server_and_client_session(
        create_server(settings, auth, business)
    ) as session:
        gateway = QueryMCPClient(session, settings)
        await gateway.validate_catalog()
        runner = ToolRunner(settings, repo, gateway=gateway)
        deps = AgentDeps(principal(), None, "run-one", "trace-one", emit=emit)
        agent = OpsAgent(settings, model=FunctionModel(model), tools=runner.tools())
        answer = await agent.run("当前有哪些设备？", deps)
        assert answer.facts and len(auth.calls) == 1 and len(repo.finished) == 1
        assert events == ["tool.started", "tool.completed"]
        assert answer.facts[0].evidenceIds[0] in deps.evidence_ids
        stored = repo.finished[0]
        evidence = [
            {
                "authorizationVersion": 1,
                "toolName": "query_devices",
                "arguments": stored[4]["arguments"],
                "resultHash": stored[5],
            }
        ]
        assert await runner.revalidate(evidence, principal(), None, "recheck")
        business.id = "different-device"
        assert not await runner.revalidate(evidence, principal(), None, "recheck")
        budget_runner = ToolRunner(
            settings.model_copy(update={"max_tool_calls": 1}), repo, gateway=gateway
        )
        with pytest.raises(ServiceError, match="RUN_BUDGET_EXCEEDED"):
            await budget_runner.execute("query_devices", {}, deps)


async def test_client_rejects_catalog_drift_and_wrong_user_results(settings):
    class BadSession:
        async def list_tools(self):
            return types.ListToolsResult(tools=[types.Tool(name="arbitrary_sql", inputSchema={})])

    with pytest.raises(ServiceError, match="MCP_CONTRACT_MISMATCH"):
        await QueryMCPClient(BadSession(), settings).validate_catalog()

    class WrongIdentity:
        async def call_tool(self, *args, **kwargs):
            return types.CallToolResult(
                content=[],
                structuredContent=QueryReply(
                    data=page(DEVICE),
                    completeness="COMPLETE",
                    freshness="UNKNOWN",
                    truncated=False,
                    effectiveArguments={},
                    userId="other-user",
                    authorizationVersion=1,
                ).model_dump(),
            )

    with pytest.raises(ServiceError, match="UNAUTHENTICATED"):
        await QueryMCPClient(WrongIdentity(), settings).fetch(
            "query_devices", {}, principal(), "trace"
        )


def test_mcp_server_import_does_not_load_agent_or_persistence(settings):
    # The parent pytest process has already imported the full Agent runtime.
    parameters = server_parameters(settings)
    modules = subprocess.check_output(
        [
            parameters.command,
            "-B",
            "-c",
            "import sys, app.mcp_server; print(*sys.modules, sep='\\n')",
        ],
        cwd=parameters.cwd,
        text=True,
    ).splitlines()
    assert "app.mcp_server" in modules
    assert not set(modules) & {
        "app.agent",
        "app.config",
        "app.investigation",
        "app.models",
        "app.repository",
        "app.tools",
        "fastapi",
        "pydantic_ai",
        "sqlalchemy",
    }


def test_child_environment_excludes_database_model_and_delegation_credentials(settings):
    parameters = server_parameters(settings)
    assert parameters.args == ["-m", "app.mcp_server"]
    assert not set(parameters.env) & {
        "AGENT_DB_HOST",
        "AGENT_DB_PASSWORD",
        "DEEPSEEK_API_KEY",
        "AGENT_DELEGATION_KEY_FILE",
    }
    assert "private-token" not in json.dumps(parameters.env)
    assert "offline-fixture-only" not in json.dumps(parameters.env)
    assert QueryMCPSettings(
        **{name: getattr(settings, name) for name in QueryMCPSettings.model_fields}
    )
    with pytest.raises(ValidationError):
        QueryMCPSettings(jwks_url="https://user:password@gateway.invalid")


@contextmanager
def identity_fixture(settings):
    """A real loopback HTTP identity/API endpoint for the stdio subprocess."""
    key = json.loads(__import__("pathlib").Path(settings.service_key_file).read_text())["keys"][0]
    public = {k: v for k, v in key.items() if k not in {"d", "p", "q", "dp", "dq", "qi"}}
    state = {"revoked": False, "reads": 0, "identities": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/jwks":
                self.send(200, {"keys": [public]})
            elif self.path.startswith("/api/v1/devices"):
                state["reads"] += 1
                self.send(
                    200, {"code": "OK", "data": page({**DEVICE, "deviceSecret": "NEVER-EXPOSE"})}
                )
            else:
                self.send(404, {})

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            assert self.path == "/internal/v1/identity/context"
            assert self.headers.get("X-Service-Authorization", "").startswith("Bearer ")
            state["identities"] += 1
            self.send(
                200,
                {
                    "code": "OK",
                    "data": {
                        "userId": "user-one",
                        "sessionId": "session-one",
                        "status": "DISABLED" if state["revoked"] else "ACTIVE",
                        "authorizationVersion": 1,
                        "permissionCodes": ["agent.use", "device.read"],
                    },
                },
            )

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{http.server_port}"
        config = settings.model_copy(
            update={
                "platform_base_url": origin,
                "device_base_url": origin,
                "fault_base_url": origin,
                "workflow_base_url": origin,
                "jwks_url": origin + "/jwks",
            }
        )
        now = int(time.time())
        token = jwt.encode(
            {
                "iss": "capyiot-gateway",
                "aud": "capyiot-api",
                "sub": "user-one",
                "sid": "session-one",
                "jti": "jti-one",
                "authz_ver": 1,
                "iat": now,
                "exp": now + 120,
            },
            jwt.algorithms.RSAAlgorithm.from_jwk(key),
            algorithm="RS256",
            headers={"kid": key["kid"]},
        )
        actor = Principal(
            "user-one", "session-one", 1, frozenset({"agent.use", "device.read"}), token
        )
        yield config, actor, state
    finally:
        http.shutdown()
        http.server_close()
        thread.join(timeout=3)


async def test_actual_stdio_server_authenticates_and_rechecks_revocation(settings):
    with identity_fixture(settings) as (config, actor, state):
        async with connect_query_mcp(config) as gateway:
            result = await gateway.fetch("query_devices", {}, actor, "stdio-query")
            assert result[0]["items"][0]["deviceId"] == "ipc-one"
            assert "NEVER-EXPOSE" not in json.dumps(result)
            state["revoked"] = True
            with pytest.raises(ServiceError, match="UNAUTHENTICATED"):
                await gateway.fetch("query_devices", {}, actor, "stdio-revoked")
        assert state["reads"] == 1 and state["identities"] == 2


async def test_stdio_process_loss_is_not_silently_replaced_by_direct_business_queries(settings):
    async with connect_query_mcp(settings) as gateway:
        pass
    with pytest.raises(ServiceError, match="MCP_QUERY_UNAVAILABLE"):
        await gateway.fetch("query_devices", {}, principal(), "after-close")


async def test_query_permission_is_enforced_before_business_read(settings):
    class RestrictedAuth:
        async def authenticate(self, token, correlation):
            actor = principal()
            return Principal(actor.user_id, actor.session_id, 1, frozenset({"agent.use"}), token)

    def forbidden(request):
        raise AssertionError("No device permission: HTTP read must not happen")

    async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden)) as http:
        server = create_server(settings, RestrictedAuth(), BusinessApiClient(http, settings))
        async with create_connected_server_and_client_session(server) as session:
            result = await session.call_tool("query_devices", {}, meta=metadata())
            assert result.isError and result.structuredContent["status"] == 403
