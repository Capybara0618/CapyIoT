"""Read-only CapyIoT MCP server. Run with python -m app.mcp_server over stdio."""

import asyncio
import logging
import re
import ssl
import sys

import httpx
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from pydantic import ValidationError

from app.auth import UserAuthenticator
from app.business_client import BusinessApiClient
from app.business_queries import CONTRACTS, BusinessQueries
from app.errors import ServiceError
from app.mcp_contract import CORRELATION_META, TOKEN_META, QueryReply
from app.query_config import QueryMCPSettings
from app.service_identity import ServiceIdentity

LOG = logging.getLogger("capyiot.mcp")


def create_server(settings, auth, business):
    server = Server("capyiot-queries", version="1.0.0")
    queries = BusinessQueries(settings)

    @server.list_tools()
    async def list_tools():
        return [
            types.Tool(
                name=name,
                description=contract[3],
                inputSchema=contract[0].model_json_schema(by_alias=True),
                outputSchema=QueryReply.model_json_schema(),
                annotations=types.ToolAnnotations(
                    readOnlyHint=True,
                    destructiveHint=False,
                    idempotentHint=True,
                    openWorldHint=False,
                ),
            )
            for name, contract in CONTRACTS.items()
        ]

    # Validate in the domain layer after authentication. Never echo rejected input.
    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        try:
            if name not in CONTRACTS:
                raise ServiceError("TOOL_NOT_ALLOWED", 403, "工具未开放")
            meta = server.request_context.meta
            values = meta.model_dump() if meta else {}
            token, correlation = values.get(TOKEN_META), values.get(CORRELATION_META)
            if not isinstance(token, str) or not 1 <= len(token) <= 16384:
                raise ServiceError("UNAUTHENTICATED", 401, "缺少用户身份")
            if not isinstance(correlation, str) or not re.fullmatch(
                r"[A-Za-z0-9_-]{1,64}", correlation
            ):
                raise ServiceError("INVALID_ARGUMENT", 400, "关联标识无效")
            async with asyncio.timeout(settings.tool_timeout_seconds):
                principal = await auth.authenticate(token, correlation)
                data, completeness, freshness, cut, effective = await queries.fetch(
                    name, arguments or {}, principal, business, correlation
                )
            return QueryReply(
                data=data,
                completeness=completeness,
                freshness=freshness,
                truncated=cut,
                effectiveArguments=effective,
                userId=principal.user_id,
                authorizationVersion=principal.authorization_version,
            ).model_dump(mode="json")
        except ServiceError as error:
            code, status = error.code, error.status
        except (ValidationError, ValueError, TypeError):
            code, status = "INVALID_ARGUMENT_OR_RESPONSE", 400
        except TimeoutError:
            code, status = "TOOL_TIMEOUT", 504
        except Exception as error:
            # Neither upstream exception messages nor credentials enter MCP content/logs.
            LOG.warning("query_failed category=%s", type(error).__name__)
            code, status = "MCP_QUERY_UNAVAILABLE", 503
        return types.CallToolResult(
            isError=True,
            content=[
                types.TextContent(type="text", text="查询未完成，不能据此判断设备正常或没有异常")
            ],
            structuredContent={"code": code, "status": status},
        )

    return server


async def main():
    # stdout belongs exclusively to MCP. Logs do not contain argument/token values.
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    settings = QueryMCPSettings(_env_file=None)
    tls = (
        True
        if settings.internal_http_test_only
        else ssl.create_default_context(cafile=settings.service_ca_file)
    )
    async with httpx.AsyncClient(
        verify=tls,
        timeout=settings.http_timeout_seconds,
        trust_env=False,
        follow_redirects=False,
        limits=httpx.Limits(max_connections=20),
    ) as http:
        business = BusinessApiClient(http, settings, ServiceIdentity(settings.service_key_file))
        auth = UserAuthenticator(http, settings, business)
        server = create_server(settings, auth, business)
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
