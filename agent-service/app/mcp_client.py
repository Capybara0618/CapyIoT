"""An application-owned, fixed stdio MCP connection; no user-configured commands/URLs."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from app.business_queries import CONTRACTS
from app.errors import ServiceError
from app.mcp_contract import CORRELATION_META, TOKEN_META, QueryReply
from app.query_config import QueryMCPSettings


class QueryMCPClient:
    def __init__(self, session, settings):
        self.session, self.settings = session, settings
        self.available = True

    async def monitor(self):
        """Only ping the local MCP process; no user, business or model requests."""
        while True:
            await asyncio.sleep(5)
            try:
                async with asyncio.timeout(3):
                    await self.session.send_ping()
            except Exception:
                self.available = False
                return

    async def validate_catalog(self):
        result = await self.session.list_tools()
        tools = {tool.name: tool for tool in result.tools}
        if result.nextCursor or len(tools) != len(result.tools) or set(tools) != set(CONTRACTS):
            raise ServiceError("MCP_CONTRACT_MISMATCH", 503, "MCP 工具目录不匹配")
        for name, contract in CONTRACTS.items():
            tool = tools[name]
            if (
                tool.inputSchema != contract[0].model_json_schema(by_alias=True)
                or tool.outputSchema != QueryReply.model_json_schema()
                or tool.description != contract[3]
            ):
                raise ServiceError("MCP_CONTRACT_MISMATCH", 503, "MCP 工具契约不匹配")

    async def fetch(self, name, arguments, principal, correlation):
        if name not in CONTRACTS:
            raise ServiceError("TOOL_NOT_ALLOWED", 403, "工具未开放")
        principal.require("agent.use")
        # This validation excludes token, userId, URL and other hidden context from arguments.
        validated = CONTRACTS[name][0].model_validate(arguments)
        try:
            result = await self.session.call_tool(
                name,
                validated.model_dump(mode="json", by_alias=True, exclude_none=True),
                meta={TOKEN_META: principal.token, CORRELATION_META: correlation},
            )
        except Exception:
            self.available = False
            raise ServiceError("MCP_QUERY_UNAVAILABLE", 503, "MCP 查询暂不可用") from None
        self.available = True
        if result.isError:
            failure = result.structuredContent or {}
            code, status = failure.get("code"), failure.get("status")
            if (
                not isinstance(code, str)
                or not code.isascii()
                or not code.replace("_", "").isalnum()
                or len(code) > 80
                or type(status) is not int
                or status not in {400, 401, 403, 404, 409, 429, 502, 503, 504}
            ):
                code, status = "MCP_QUERY_UNAVAILABLE", 503
            raise ServiceError(code, status, "查询未完成，请核查权限或稍后重试")
        try:
            if (
                len(json.dumps(result.structuredContent, ensure_ascii=False))
                > self.settings.max_tool_result_chars + 16000
            ):
                raise ValueError("Oversized MCP result")
            reply = QueryReply.model_validate(result.structuredContent)
            if (
                reply.userId != principal.user_id
                or reply.authorizationVersion != principal.authorization_version
            ):
                raise ServiceError("UNAUTHENTICATED", 401, "用户授权已变化")
            CONTRACTS[name][1].model_validate(reply.data)
            CONTRACTS[name][0].model_validate(reply.effectiveArguments)
        except (ValidationError, ValueError, TypeError):
            raise ServiceError("MCP_INVALID_RESPONSE", 502, "MCP 查询结果不符合契约") from None
        return (
            reply.data,
            reply.completeness,
            reply.freshness,
            reply.truncated,
            reply.effectiveArguments,
        )


def server_parameters(settings):
    root = Path(__file__).resolve().parents[1]
    # SDK inherits only its OS allowlist plus these explicit query settings.
    # In particular, do not pass DB credentials, model keys or delegation signing keys.
    env = {
        "AGENT_" + name.upper(): json.dumps(getattr(settings, name))
        if isinstance(getattr(settings, name), (bool, int, float))
        else str(getattr(settings, name))
        for name in QueryMCPSettings.model_fields
    }
    env.update(PYTHONPATH=str(root), PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        env=env,
        cwd=root,
    )


@asynccontextmanager
async def connect_query_mcp(settings):
    async with stdio_client(server_parameters(settings)) as (read, write):
        async with ClientSession(
            read, write, read_timeout_seconds=timedelta(seconds=settings.tool_timeout_seconds + 5)
        ) as session:
            await session.initialize()
            gateway = QueryMCPClient(session, settings)
            await gateway.validate_catalog()
            monitor = asyncio.create_task(gateway.monitor())
            try:
                yield gateway
            finally:
                monitor.cancel()
                await asyncio.gather(monitor, return_exceptions=True)
                gateway.available = False
