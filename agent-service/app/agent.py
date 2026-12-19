import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from openai import AsyncOpenAI
from pydantic_ai import (
    Agent,
    InstructionCapabilityPart,
    ModelRetry,
    OperatorSource,
    OperatorText,
    RunContext,
    Tool,
    UsageLimits,
)
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelRequestTimeout,
    ModelTimeoutError,
    OutputTokenLimitExceeded,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIChatModelSettings
from pydantic_ai.providers.deepseek import DeepSeekProvider
from pydantic_ai.usage import RunUsage

from app.business_client import BusinessApiClient, Principal
from app.config import Settings
from app.dialogue import conversation_zone
from app.draft_intent import requested_proposal
from app.errors import ServiceError
from app.inquiry import Inquiry, make_inquiry
from app.investigation import Answer, EvidenceBook, Investigation, Selection

ALLOWLIST = frozenset(
    {
        "query_devices",
        "get_device_detail",
        "get_device_status_history",
        "query_anomalies",
        "get_incident_detail",
        "query_incidents",
        "get_topology_context",
        "query_work_orders",
        "get_maintenance_history",
        "prepare_work_order",
    }
)


async def no_event(_event, _data):
    pass


@dataclass
class AgentDeps:
    principal: Principal
    business: BusinessApiClient
    run_id: str
    correlation_id: str
    evidence_ids: set[str] = field(default_factory=set)
    incomplete: bool = False
    emit: Callable[[str, dict], Awaitable[None]] = field(default=no_event, repr=False)
    book: EvidenceBook = field(default_factory=EvidenceBook, repr=False)
    query_fingerprints: set[str] = field(default_factory=set, repr=False)
    draft_requested: bool = False
    draft_plan: Investigation | None = field(default=None, repr=False)
    time_zone: str | None = None
    reference_time: datetime | None = None
    inquiry: Inquiry | None = field(default=None, repr=False)


@dataclass(kw_only=True)
class BudgetNotice(InstructionCapabilityPart, namespace="capyiot_budget"):
    pass


@dataclass(kw_only=True)
class QueryNotice(InstructionCapabilityPart, namespace="capyiot_query"):
    pass


class QueryGuidance(AbstractCapability[AgentDeps]):
    async def prepare_tools(self, ctx, tool_defs):
        if (
            ctx.deps.draft_requested and not ctx.deps.book.draft_ready
            and {"agent.draft.prepare", "workorder.create"} <= ctx.deps.principal.permissions
        ):
            return tool_defs
        return [tool for tool in tool_defs if tool.name != "prepare_work_order"]

    async def before_model_request(self, ctx, request_context):
        guidance = ctx.deps.book.guidance()
        if ctx.deps.inquiry is not None:
            inquiry = ctx.deps.inquiry
            objective = "" if "ACCESS" in ctx.deps.book.conditions else inquiry.scope.guidance()
            guidance = " ".join(filter(None, [guidance, objective, inquiry.guidance()]))
        if guidance:
            ctx.enqueue(
                QueryNotice(
                    content=OperatorText("本轮查询限制，按实际问题取舍。" + guidance),
                    source=OperatorSource(),
                    scope="request",
                )
            )
        return request_context


@dataclass
class QueryBudget(AbstractCapability[AgentDeps]):
    """Reserve a final model response instead of advertising queries until the hard stop."""

    response_token_limit: int = 4096

    @staticmethod
    def remaining(ctx):
        limits = ctx.usage_limits
        if limits is None:
            return None, None, None
        return (
            None if limits.request_limit is None else limits.request_limit - ctx.usage.requests,
            None
            if limits.tool_calls_limit is None
            else limits.tool_calls_limit - ctx.usage.tool_calls,
            None
            if limits.output_tokens_limit is None
            else limits.output_tokens_limit - ctx.usage.output_tokens,
        )

    def closing(self, ctx):
        requests, tools, tokens = self.remaining(ctx)
        return (
            requests is not None
            and requests <= 1
            or tools is not None
            and tools <= 0
            or tokens is not None
            and tokens <= self.response_token_limit
        )

    async def prepare_tools(self, ctx, tool_defs):
        return [] if self.closing(ctx) else tool_defs

    async def before_model_request(self, ctx, request_context):
        requests, tools, tokens = self.remaining(ctx)
        if (
            self.closing(ctx)
            or requests is not None
            and requests <= 3
            or tools is not None
            and tools <= 2
        ):
            ctx.enqueue(
                BudgetNotice(
                    content=OperatorText(
                        f"运行剩余预算：模型响应 {requests} 次，业务工具 {tools} 次，输出 Token {tokens}。"
                        "请及时完成结构化最终回答。查询工具不可用时使用已有证据作答，缺失或未查询信息放入 gaps，"
                        "不要重复查询相同事实或宣称未经查询的结论。每次响应的工具调用总数不能超过剩余业务工具次数；"
                        "保留最后一次模型响应用来作答。尚有查询机会时优先补能回答用户原问题的直接证据，"
                        "同条件已有设备列表、故障或工单列表无需重新查询。"
                    ),
                    source=OperatorSource(),
                    scope="request",
                )
            )
        return request_context


class OpsAgent:
    def __init__(
        self,
        settings: Settings,
        *,
        model: Model | None = None,
        tools: tuple[Tool, ...] = (),
        provider: DeepSeekProvider | None = None,
    ):
        self.settings = settings
        if any(tool.name not in ALLOWLIST for tool in tools) or len(
            {tool.name for tool in tools}
        ) != len(tools):
            raise ValueError("Only explicitly registered CapyIoT business tools are allowed")
        self.provider = None
        if model is None:
            # Dedicated provider client; never share the business user's token or its HTTP pool.
            self.provider = provider or DeepSeekProvider(
                openai_client=AsyncOpenAI(
                    api_key=settings.deepseek_api_key.get_secret_value(),
                    base_url=settings.deepseek_base_url,
                    max_retries=0,
                    timeout=settings.model_timeout_seconds,
                )
            )
            model = OpenAIChatModel(settings.deepseek_model, provider=self.provider)
        prompt = (
            Path(__file__).with_name("prompts").joinpath("system.md").read_text(encoding="utf-8")
        )
        self.agent = Agent(
            model,
            deps_type=AgentDeps,
            output_type=Selection,
            instructions=prompt,
            tools=tools,
            retries=1,
            capabilities=[
                QueryGuidance(), QueryBudget(response_token_limit=settings.max_output_tokens)
            ],
            model_settings=OpenAIChatModelSettings(
                thinking=False, max_tokens=settings.max_output_tokens, parallel_tool_calls=False
            ),
        )
        self.agent.instrument = False
        self.registered_tools = frozenset(tool.name for tool in tools)
        self.slots = asyncio.BoundedSemaphore(settings.max_concurrent_runs)
        logging.getLogger("openai").setLevel(logging.WARNING)
        logging.getLogger("httpx2").setLevel(logging.WARNING)

        @self.agent.instructions
        def query_clock(ctx: RunContext[AgentDeps]) -> str:
            now = ctx.deps.reference_time or datetime.now(UTC).replace(microsecond=0)
            local = now.astimezone(timezone(timedelta(hours=8)))
            zone = ctx.deps.time_zone or "Asia/Shanghai"
            return (
                f"本轮查询参考时刻为 {now.isoformat()}，北京时间 {local.isoformat()}。"
                f"当前问题明确指定的时区优先，其余日期和钟点按{zone}解释。"
                f"工具统一传 UTC。查询跨度上限为 {settings.max_query_days} 天。"
            )

        @self.agent.output_validator
        def verify_evidence(ctx: RunContext[AgentDeps], selection: Selection):
            output = ctx.deps.book.resolve(selection)
            if output is None or any(
                item.evidenceId not in ctx.deps.evidence_ids for item in output.findings
            ):
                logging.getLogger("capyiot.agent").info(
                    "answer_rejected run=%s reason=UNKNOWN_REFERENCE", ctx.deps.run_id
                )
                raise ModelRetry("请使用本轮已完成的查询引用，无法核实时请说明证据缺口。")
            reason = ctx.deps.book.reject_reason(output)
            if not reason and ctx.deps.inquiry is not None:
                reason = ctx.deps.inquiry.scope.reject_reason(output)
            if reason:
                logging.getLogger("capyiot.agent").info(
                    "answer_rejected run=%s reason=UNSUPPORTED_SELECTION", ctx.deps.run_id
                )
                raise ModelRetry(reason)
            return output

    async def _investigate(self, content, deps, **options):
        if not deps.draft_requested or "prepare_work_order" not in self.registered_tools:
            return (await self.agent.run(content, deps=deps, **options)).output
        # Iteration yields each node before it runs. Once our own draft tool has
        # committed a verified proposal, no provider-generated summary is needed.
        async with self.agent.iter(content, deps=deps, **options) as run:
            async for node in run:
                if deps.draft_plan is not None and self.agent.is_model_request_node(node):
                    plan = deps.draft_plan
                    if (
                        not deps.book.draft_ready
                        or any(item.evidenceId not in deps.evidence_ids for item in plan.findings)
                        or deps.book.reject_reason(plan)
                    ):
                        raise ServiceError("DRAFT_EVIDENCE_INVALID", 409, "草稿证据无法核实")
                    return plan
        if run.result is None:
            raise ServiceError("MODEL_INVALID_OUTPUT", 502, "模型未返回可核查的有效回答")
        return run.result.output

    async def run(self, content: str, deps: AgentDeps, *, history=None) -> Answer:
        deps.principal.require("agent.use")
        if not content.strip() or len(content) > self.settings.max_input_chars:
            raise ServiceError("INVALID_ARGUMENT", 400, "消息为空或超出输入上限")
        deps.draft_requested = requested_proposal(content)
        deps.draft_plan = None
        deps.time_zone = conversation_zone(content) or getattr(history, "time_zone", None)
        deps.inquiry = make_inquiry()
        deps.reference_time = datetime.now(UTC).replace(microsecond=0)
        if deps.inquiry is not None and not deps.draft_requested:
            deps.inquiry.scope.begin(content, history, now=deps.reference_time)
        usage = RunUsage()
        try:
            async with asyncio.timeout(self.settings.run_timeout_seconds):
                async with self.slots:
                    result = await self._investigate(
                        content,
                        deps=deps,
                        message_history=history,
                        usage=usage,
                        usage_limits=UsageLimits(
                            request_limit=self.settings.max_model_requests,
                            tool_calls_limit=self.settings.max_tool_calls,
                            output_tokens_limit=self.settings.run_output_token_budget,
                        ),
                    )
                    if deps.inquiry is not None:
                        deps.inquiry.scope.access_blocked = "ACCESS" in deps.book.conditions
                    plan = deps.inquiry.finish(result) if deps.inquiry else result
                    return deps.book.render(plan)
        except (TimeoutError, ModelRequestTimeout, ModelTimeoutError):
            raise ServiceError("MODEL_TIMEOUT", 504, "模型运行超时，请稍后重试") from None
        except UsageLimitExceeded:
            logging.getLogger("capyiot.agent").info(
                "run_budget_exceeded run=%s requests=%s tool_calls=%s output_tokens=%s",
                deps.run_id,
                usage.requests,
                usage.tool_calls,
                usage.output_tokens,
            )
            raise ServiceError("RUN_BUDGET_EXCEEDED", 409, "本次运行已达到预算上限") from None
        except OutputTokenLimitExceeded:
            logging.getLogger("capyiot.agent").info(
                "answer_rejected run=%s reason=OUTPUT_TRUNCATED", deps.run_id
            )
            raise ServiceError(
                "MODEL_OUTPUT_TOO_LONG", 502, "模型回答超出长度限制，请缩小查询范围"
            ) from None
        except UnexpectedModelBehavior as error:
            # Only exception class names: provider bodies and validation inputs can
            # contain business text, so never stringify the exception/cause.
            chain, current = [], error
            while current is not None and len(chain) < 4 and type(current).__name__ not in chain:
                chain.append(type(current).__name__)
                current = current.__cause__
            logging.getLogger("capyiot.agent").info(
                "answer_rejected run=%s reason=INVALID_OUTPUT category=%s cause_types=%s requests=%s output_tokens=%s",
                deps.run_id,
                type(error).__name__,
                ",".join(chain),
                usage.requests,
                usage.output_tokens,
            )
            raise ServiceError("MODEL_INVALID_OUTPUT", 502, "模型未返回可核查的有效回答") from None
        except ModelAPIError:
            raise ServiceError("MODEL_UNAVAILABLE", 503, "模型服务暂不可用") from None
        finally:
            logging.getLogger("capyiot.agent").info(
                "run_usage run=%s model_requests=%s tool_calls=%s input_tokens=%s output_tokens=%s",
                deps.run_id,
                usage.requests,
                usage.tool_calls,
                usage.input_tokens,
                usage.output_tokens,
            )

    async def close(self):
        if self.provider is not None:
            await self.provider.client.close()
