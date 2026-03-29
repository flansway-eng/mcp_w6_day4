from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shlex
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from autogen_core import AgentId, FunctionCall, MessageContext, RoutedAgent, SingleThreadedAgentRuntime, message_handler
from autogen_core.model_context import BufferedChatCompletionContext, ChatCompletionContext
from autogen_core.models import (
    AssistantMessage,
    ChatCompletionClient,
    FunctionExecutionResult,
    FunctionExecutionResultMessage,
    LLMMessage,
    SystemMessage,
    UserMessage,
)
from autogen_ext.models.openai import OpenAIChatCompletionClient
from autogen_ext.tools.mcp import McpWorkbench, StdioServerParams


@dataclass
class WorkerTask:
    task: str


@dataclass
class WorkerReply:
    agent: str
    raw_text: str
    data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TradeRequest:
    symbol: str
    shares: int
    min_cash_after: int = 2000


@dataclass
class TradeDecision:
    symbol: str
    shares: int
    market_price: float | None
    rounded_price: int | None
    cash_now: int | None
    cash_after: int | None
    decision: str
    reason: str
    top_news: List[str] = field(default_factory=list)
    research_summary: str = ""
    market_source: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExecutionRequest:
    symbol: str
    shares: int
    side: str
    rounded_price: int | None = None


@dataclass
class ExecutionReply:
    executed: bool
    raw_text: str
    data: Dict[str, Any] = field(default_factory=dict)


def _extract_json_object(text: str) -> Dict[str, Any]:
    if not text:
        return {}
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except Exception:
        pass

    decoder = json.JSONDecoder()
    for idx, ch in enumerate(cleaned):
        if ch == "{":
            try:
                obj, _ = decoder.raw_decode(cleaned[idx:])
                if isinstance(obj, dict):
                    return obj
                return {"value": obj}
            except Exception:
                continue
    return {}


def _to_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"-?\d+(?:\.\d+)?", str(value).replace(",", ""))
    return float(match.group()) if match else None


def _to_int(value: Any) -> Optional[int]:
    flt = _to_float(value)
    return int(round(flt)) if flt is not None else None


def _pick(mapping: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return default


def _find_server_entry(server_dir: Path) -> Path:
    preferred = [
        "server.py",
        "mcp_server.py",
        "main.py",
        "app.py",
        "00_server.py",
        "01_server.py",
        "00_mcp_server.py",
        "01_mcp_server.py",
    ]
    for name in preferred:
        candidate = server_dir / name
        if candidate.exists():
            return candidate

    candidates = [
        p
        for p in sorted(server_dir.glob("*.py"))
        if "seed" not in p.name.lower()
        and "test" not in p.name.lower()
        and not p.name.startswith("__")
    ]
    if not candidates:
        raise FileNotFoundError(f"No MCP server entrypoint found in {server_dir}")
    return candidates[0]


def _server_has_entry(server_dir: Path) -> bool:
    try:
        _find_server_entry(server_dir)
        return True
    except FileNotFoundError:
        return False


def _make_stdio_server_params(server_dir: Path) -> StdioServerParams:
    entry = _find_server_entry(server_dir)
    cmd = f"cd {shlex.quote(str(server_dir))} && uv run python {shlex.quote(entry.name)}"
    return StdioServerParams(command="bash", args=["-lc", cmd])


def _make_model_client() -> ChatCompletionClient:
    model = (
        os.getenv("DEEPSEEK_MODEL")
        or os.getenv("OPENAI_MODEL")
        or os.getenv("MODEL")
        or "gpt-4.1-mini"
    )
    api_key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY")
    base_url = os.getenv("DEEPSEEK_BASE_URL") or os.getenv("OPENAI_BASE_URL")

    kwargs: Dict[str, Any] = {
        "model": model,
    }

    if api_key:
        kwargs["api_key"] = api_key
    if base_url:
        kwargs["base_url"] = base_url

    known_openai_prefixes = (
        "gpt-4",
        "gpt-3.5",
        "o1",
        "o3",
        "o4",
        "text-embedding-",
    )

    is_non_openai_model = not model.startswith(known_openai_prefixes)

    if is_non_openai_model:
        kwargs["model_info"] = {
            "vision": False,
            "function_calling": True,
            "json_output": True,
            "structured_output": False,
            "family": "unknown",
        }

    return OpenAIChatCompletionClient(**kwargs)


def _format_decision(decision: TradeDecision) -> str:
    lines = [
        "=== DECISION (ManagerAgent) ===",
        f"Symbol: {decision.symbol}",
        f"Market price: {decision.market_price} (rounded={decision.rounded_price}) | source={decision.market_source or 'unknown'}",
        f"Shares: {decision.shares} | Cost: {(decision.rounded_price or 0) * decision.shares if decision.rounded_price is not None else 'unknown'}",
        f"Cash now: {decision.cash_now}",
        f"Cash after: {decision.cash_after}",
        f"Decision: {decision.decision}",
        f"Reason: {decision.reason}",
    ]
    if decision.research_summary:
        lines.append(f"Research summary: {decision.research_summary}")
    if decision.top_news:
        lines.append("Top news:")
        lines.extend([f"- {item}" for item in decision.top_news[:5]])
    return "\n".join(lines)


def _format_report(reply: WorkerReply) -> str:
    data = reply.data or {}
    report_text = _pick(data, "report_text", "account_report", "summary", default="")
    if isinstance(report_text, str) and report_text.strip():
        return report_text.strip()

    cash = _pick(data, "cash", "cash_now", default="unknown")
    holdings = _pick(data, "holdings", default={})
    txs = _pick(data, "last_transactions", "transactions", default=[])

    lines = ["=== ACCOUNT REPORT ===", f"Cash: {cash}", "Holdings:"]
    if isinstance(holdings, dict) and holdings:
        for symbol, qty in holdings.items():
            lines.append(f"- {symbol}: {qty}")
    else:
        lines.append("- none")
    if isinstance(txs, list):
        lines.append("Last transactions:")
        if txs:
            lines.extend([f"- {str(tx)}" for tx in txs[:10]])
        else:
            lines.append("- none")
    return "\n".join(lines)


def _make_known_server_params(base_dir: Path, servers_dir: Path) -> tuple[StdioServerParams, StdioServerParams, Optional[StdioServerParams]]:
    accounts_dir = servers_dir / "accounts"
    market_dir = servers_dir / "market"

    brave_key = (os.getenv("BRAVE_API_KEY") or "").strip()

    accounts_params = StdioServerParams(
        command="bash",
        args=[
            "-lc",
            f"cd {shlex.quote(str(accounts_dir))} && uv run python mcp_server_accounts.py",
        ],
        env={"MCP_LOG_LEVEL": "WARNING"},
        read_timeout_seconds=15,
    )

    market_params = StdioServerParams(
        command="bash",
        args=[
            "-lc",
            f"cd {shlex.quote(str(market_dir))} && uv run --env-file {shlex.quote(str(base_dir / '.env'))} python market_server.py",
        ],
        env={"MCP_LOG_LEVEL": "WARNING"},
        read_timeout_seconds=15,
    )

    research_params = None
    if brave_key:
        research_params = StdioServerParams(
            command="npx",
            args=["-y", "@brave/brave-search-mcp-server", "--transport", "stdio"],
            env={
                "BRAVE_API_KEY": brave_key,
                "MCP_LOG_LEVEL": "WARNING",
            },
            read_timeout_seconds=15,
        )

    return accounts_params, market_params, research_params


def _decision_prompt_label(decision: str) -> str:
    if decision.upper() in {"BUY", "SELL"}:
        return decision.upper()
    return "TRADE"


class JsonWorkbenchAgent(RoutedAgent):
    def __init__(
        self,
        description: str,
        system_prompt: str,
        model_client: ChatCompletionClient,
        workbench: Any,
        buffer_size: int = 12,
    ) -> None:
        super().__init__(description)
        self._system_messages: List[LLMMessage] = [SystemMessage(content=system_prompt)]
        self._model_client = model_client
        self._workbench = workbench
        self._model_context: ChatCompletionContext = BufferedChatCompletionContext(buffer_size=buffer_size)

    async def _run_tool_loop(self, prompt: str, ctx: MessageContext) -> str:
        await self._model_context.add_message(UserMessage(content=prompt, source="user"))
        create_result = await self._model_client.create(
            messages=self._system_messages + (await self._model_context.get_messages()),
            tools=(await self._workbench.list_tools()),
            cancellation_token=ctx.cancellation_token,
        )

        while isinstance(create_result.content, list) and all(
            isinstance(call, FunctionCall) for call in create_result.content
        ):
            await self._model_context.add_message(
                AssistantMessage(content=create_result.content, source="assistant")
            )
            results: List[Any] = []
            for call in create_result.content:
                args = json.loads(call.arguments) if call.arguments else {}
                result = await self._workbench.call_tool(
                    call.name,
                    arguments=args,
                    cancellation_token=ctx.cancellation_token,
                )
                results.append(result)

            await self._model_context.add_message(
                FunctionExecutionResultMessage(
                    content=[
                        FunctionExecutionResult(
                            call_id=call.id,
                            content=result.to_text(),
                            is_error=result.is_error,
                            name=result.name,
                        )
                        for call, result in zip(create_result.content, results, strict=False)
                    ]
                )
            )
            create_result = await self._model_client.create(
                messages=self._system_messages + (await self._model_context.get_messages()),
                tools=(await self._workbench.list_tools()),
                cancellation_token=ctx.cancellation_token,
            )

        assert isinstance(create_result.content, str)
        await self._model_context.add_message(AssistantMessage(content=create_result.content, source="assistant"))
        return create_result.content

    @message_handler
    async def handle_task(self, message: WorkerTask, ctx: MessageContext) -> WorkerReply:
        raw_text = await self._run_tool_loop(message.task, ctx)
        return WorkerReply(agent=self.id.type, raw_text=raw_text, data=_extract_json_object(raw_text))


class StaticJsonAgent(RoutedAgent):
    def __init__(self, description: str, payload: Dict[str, Any]) -> None:
        super().__init__(description)
        self._payload = payload

    @message_handler
    async def handle_task(self, message: WorkerTask, ctx: MessageContext) -> WorkerReply:
        payload = dict(self._payload)
        return WorkerReply(agent=self.id.type, raw_text=json.dumps(payload), data=payload)


class RiskAgent(RoutedAgent):
    def __init__(self, description: str) -> None:
        super().__init__(description)

    @message_handler
    async def handle_task(self, message: WorkerTask, ctx: MessageContext) -> WorkerReply:
        payload = _extract_json_object(message.task)
        symbol = str(_pick(payload, "symbol", default="UNKNOWN"))
        shares = int(_pick(payload, "shares", default=0))
        min_cash_after = int(_pick(payload, "min_cash_after", default=2000))

        market = _pick(payload, "market", default={}) or {}
        accounts = _pick(payload, "accounts", default={}) or {}
        research = _pick(payload, "research", default={}) or {}

        rounded_price = _to_int(_pick(market, "rounded_price", "price_rounded", "market_price"))
        market_price = _to_float(_pick(market, "market_price", "price", "last_price"))
        cash_now = _to_int(_pick(accounts, "cash", "cash_now", "available_cash"))

        cost = (rounded_price or 0) * shares if rounded_price is not None else None
        cash_after = (cash_now - cost) if (cash_now is not None and cost is not None) else None

        negative_markers = (
            "downgrade",
            "lawsuit",
            "investigation",
            "miss",
            "warning",
            "fraud",
            "ban",
            "recall",
        )
        research_blob = json.dumps(research, ensure_ascii=False).lower()
        has_negative_signal = any(marker in research_blob for marker in negative_markers)

        if rounded_price is None or cash_now is None or cash_after is None:
            decision = "HOLD"
            reason = "Missing market or account data; unable to validate trade safely."
        elif cash_after < min_cash_after:
            decision = "HOLD"
            reason = f"Cash guardrail violated: cash_after={cash_after} < {min_cash_after}."
        elif has_negative_signal:
            decision = "HOLD"
            reason = f"Negative research signal detected; manual review required before trading {symbol}."
        else:
            decision = "BUY"
            reason = f"Cash OK: cash_after={cash_after} >= {min_cash_after}."

        result = {
            "symbol": symbol,
            "shares": shares,
            "market_price": market_price,
            "rounded_price": rounded_price,
            "cash_now": cash_now,
            "cash_after": cash_after,
            "decision": decision,
            "reason": reason,
        }
        return WorkerReply(agent=self.id.type, raw_text=json.dumps(result), data=result)


class ManagerAgent(RoutedAgent):
    def __init__(
        self,
        description: str,
        research_agent_id: AgentId,
        market_agent_id: AgentId,
        accounts_agent_id: AgentId,
        risk_agent_id: AgentId,
    ) -> None:
        super().__init__(description)
        self._research_agent_id = research_agent_id
        self._market_agent_id = market_agent_id
        self._accounts_agent_id = accounts_agent_id
        self._risk_agent_id = risk_agent_id

    @message_handler
    async def handle_trade_request(self, message: TradeRequest, ctx: MessageContext) -> TradeDecision:
        symbol = message.symbol.upper()

        research_prompt = f"""
You are the Research agent.
Use the MCP tools available to gather recent research on {symbol}.
Return STRICT JSON only with this schema:
{{
  "symbol": "{symbol}",
  "research_summary": "2-4 short sentences",
  "top_news": ["headline 1", "headline 2", "headline 3", "headline 4", "headline 5"]
}}
"""

        market_prompt = f"""
You are the Market agent.
Use the MCP tools available to get the latest usable trading price for {symbol}.
Return STRICT JSON only with this schema:
{{
  "symbol": "{symbol}",
  "market_price": 0,
  "rounded_price": 0,
  "price_source": "source label"
}}
"""

        accounts_prompt = f"""
You are the Accounts agent.
Use the MCP tools available to inspect the account before trading {symbol}.
Return STRICT JSON only with this schema:
{{
  "cash": 0,
  "holdings": {{"{symbol}": 0}},
  "report_text": "Short human-readable account report before trade"
}}
"""

        research_reply, market_reply, accounts_reply = await asyncio.gather(
            self.send_message(WorkerTask(task=research_prompt), self._research_agent_id),
            self.send_message(WorkerTask(task=market_prompt), self._market_agent_id),
            self.send_message(WorkerTask(task=accounts_prompt), self._accounts_agent_id),
        )

        risk_payload = {
            "symbol": symbol,
            "shares": message.shares,
            "min_cash_after": message.min_cash_after,
            "research": research_reply.data,
            "market": market_reply.data,
            "accounts": accounts_reply.data,
        }
        risk_reply = await self.send_message(
            WorkerTask(task=json.dumps(risk_payload, ensure_ascii=False)),
            self._risk_agent_id,
        )

        market_price = _to_float(_pick(market_reply.data, "market_price", "price", "last_price"))
        rounded_price = _to_int(_pick(market_reply.data, "rounded_price", "price_rounded", "market_price"))
        cash_now = _to_int(_pick(accounts_reply.data, "cash", "cash_now", "available_cash"))
        cost = (rounded_price or 0) * message.shares if rounded_price is not None else None
        cash_after = cash_now - cost if (cash_now is not None and cost is not None) else None

        decision = TradeDecision(
            symbol=symbol,
            shares=message.shares,
            market_price=market_price,
            rounded_price=rounded_price,
            cash_now=cash_now,
            cash_after=cash_after,
            decision=str(_pick(risk_reply.data, "decision", default="HOLD")).upper(),
            reason=str(_pick(risk_reply.data, "reason", default="No reason provided.")),
            top_news=list(_pick(research_reply.data, "top_news", default=[]))[:5],
            research_summary=str(_pick(research_reply.data, "research_summary", default="")),
            market_source=str(_pick(market_reply.data, "price_source", "source", default="unknown")),
            raw={
                "research": research_reply.data,
                "market": market_reply.data,
                "accounts": accounts_reply.data,
                "risk": risk_reply.data,
            },
        )
        return decision


async def async_main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--shares", required=True, type=int)
    parser.add_argument("--execute", type=int, default=0)
    parser.add_argument("--confirm", type=int, default=0)
    parser.add_argument("--min-cash-after", type=int, default=2000)
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent
    servers_dir = base_dir / "servers"

    model_client = _make_model_client()

    async with AsyncExitStack() as stack:
        accounts_params, market_params, research_params = _make_known_server_params(base_dir, servers_dir)

        accounts_workbench = await stack.enter_async_context(
            McpWorkbench(accounts_params)
        )

        market_workbench = await stack.enter_async_context(
            McpWorkbench(market_params)
        )

        research_workbench = None
        if research_params is not None:
            research_workbench = await stack.enter_async_context(
                McpWorkbench(research_params)
            )
        else:
            print("[WARN] BRAVE_API_KEY absent; proceeding with fallback research agent.")

        execution_workbench = accounts_workbench

        runtime = SingleThreadedAgentRuntime()

        if research_workbench is not None:
            await JsonWorkbenchAgent.register(
                runtime,
                "research_agent",
                lambda: JsonWorkbenchAgent(
                    description="ResearchAgent",
                    system_prompt=(
                        "You are ResearchAgent. You may use MCP tools to gather recent research and news. "
                        "Always return strict JSON only. Never add markdown."
                    ),
                    model_client=model_client,
                    workbench=research_workbench,
                ),
            )
        else:
            await StaticJsonAgent.register(
                runtime,
                "research_agent",
                lambda: StaticJsonAgent(
                    description="ResearchAgentFallback",
                    payload={
                        "symbol": args.symbol.upper(),
                        "research_summary": "Research MCP server unavailable; proceeding without research context.",
                        "top_news": [],
                    },
                ),
            )

        await JsonWorkbenchAgent.register(
            runtime,
            "market_agent",
            lambda: JsonWorkbenchAgent(
                description="MarketAgent",
                system_prompt=(
                    "You are MarketAgent. You may use MCP tools to obtain a current or cached trading price. "
                    "Always return strict JSON only. Never add markdown."
                ),
                model_client=model_client,
                workbench=market_workbench,
            ),
        )

        await JsonWorkbenchAgent.register(
            runtime,
            "accounts_agent",
            lambda: JsonWorkbenchAgent(
                description="AccountsAgent",
                system_prompt=(
                    "You are AccountsAgent. You inspect account cash, holdings, and recent transactions. "
                    "Always return strict JSON only. Never add markdown."
                ),
                model_client=model_client,
                workbench=accounts_workbench,
            ),
        )

        await JsonWorkbenchAgent.register(
            runtime,
            "execution_agent",
            lambda: JsonWorkbenchAgent(
                description="ExecutionAgent",
                system_prompt=(
                    "You are ExecutionAgent. Execute only the trade explicitly requested in the user task. "
                    "Use MCP tools only as needed. Always return strict JSON only. Never add markdown."
                ),
                model_client=model_client,
                workbench=execution_workbench,
            ),
        )

        await RiskAgent.register(
            runtime,
            "risk_agent",
            lambda: RiskAgent(description="RiskAgent"),
        )

        await ManagerAgent.register(
            runtime,
            "manager_agent",
            lambda: ManagerAgent(
                description="ManagerAgent",
                research_agent_id=AgentId("research_agent", "default"),
                market_agent_id=AgentId("market_agent", "default"),
                accounts_agent_id=AgentId("accounts_agent", "default"),
                risk_agent_id=AgentId("risk_agent", "default"),
            ),
        )

        runtime.start()

        decision = await runtime.send_message(
            TradeRequest(
                symbol=args.symbol.upper(),
                shares=args.shares,
                min_cash_after=args.min_cash_after,
            ),
            AgentId("manager_agent", "default"),
        )

        print()
        print(_format_decision(decision))
        print()

        if args.execute and decision.decision in {"BUY", "SELL"}:
            approved = True
            if args.confirm:
                answer = input(f"Proceed with {_decision_prompt_label(decision.decision)}? (y/n)> ").strip().lower()
                approved = answer == "y"

            if approved:
                execution_prompt = f"""
You are the Execution agent.
Execute exactly this trade with available MCP tools:
- side: {decision.decision}
- symbol: {decision.symbol}
- shares: {decision.shares}
- reference_price: {decision.rounded_price}

Return STRICT JSON only with this schema:
{{
  "executed": true,
  "side": "{decision.decision}",
  "symbol": "{decision.symbol}",
  "shares": {decision.shares},
  "execution_summary": "short confirmation",
  "fill_price": {decision.rounded_price or 0}
}}
"""
                execution_reply = await runtime.send_message(
                    WorkerTask(task=execution_prompt),
                    AgentId("execution_agent", "default"),
                )
                print("=== EXECUTION ===")
                print(execution_reply.raw_text)
                print()
            else:
                print("=== EXECUTION ===")
                print("Trade cancelled by user.")
                print()

        report_prompt = f"""
You are the Accounts agent.
Use the MCP tools available to produce the latest post-trade account report for {decision.symbol}.
Return STRICT JSON only with this schema:
{{
  "cash": 0,
  "holdings": {{"{decision.symbol}": 0}},
  "last_transactions": ["..."],
  "report_text": "Human-readable post-trade report"
}}
"""
        report_reply = await runtime.send_message(
            WorkerTask(task=report_prompt),
            AgentId("accounts_agent", "default"),
        )
        print(_format_report(report_reply))

        await runtime.stop_when_idle()

    await model_client.close()


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()