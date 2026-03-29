import asyncio
import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from autogen_core import (
    RoutedAgent,
    MessageContext,
    SingleThreadedAgentRuntime,
    AgentId,
    message_handler,
)

# ============================================================
# 1) Messages (événements)
# ============================================================
@dataclass
class StartDecision:
    symbol: str
    shares: int
    execute: bool
    confirm: bool

@dataclass
class PriceRequest:
    symbol: str

@dataclass
class PriceResult:
    symbol: str
    ok: bool
    price: float | None
    source: str | None
    error: str | None

@dataclass
class ResearchRequest:
    symbol: str
    count: int

@dataclass
class ResearchResult:
    symbol: str
    ok: bool
    headlines: list[str]
    error: str | None

@dataclass
class BalanceRequest:
    pass

@dataclass
class BalanceResult:
    ok: bool
    cash: int
    error: str | None

@dataclass
class DecisionInputs:
    symbol: str
    shares: int
    price: float
    price_source: str
    cash: int
    headlines: list[str]

@dataclass
class RiskDecision:
    symbol: str
    shares: int
    price: float
    price_int: int
    cost: int
    cash_now: int
    cash_after: int
    decision: str   # BUY/HOLD
    reason: str
    headlines: list[str]
    execute: bool
    confirm: bool

@dataclass
class ExecuteBuy:
    symbol: str
    shares: int
    price: float

@dataclass
class TradeResult:
    ok: bool
    payload_text: str

@dataclass
class ReportRequest:
    limit: int

@dataclass
class ReportResult:
    ok: bool
    text: str

@dataclass
class FinalAnswer:
    text: str


# ============================================================
# 2) MCP stack (3 serveurs)
# ============================================================
class MCPStack:
    def __init__(self, accounts: ClientSession, market: ClientSession, brave: ClientSession):
        self.accounts = accounts
        self.market = market
        self.brave = brave

    async def get_market_price(self, symbol: str) -> dict:
        r = await self.market.call_tool("get_share_price_tool", {"symbol": symbol})
        return json.loads(r.content[0].text)

    async def brave_search_raw(self, query: str, count: int = 5) -> str:
        r = await self.brave.call_tool(
            "brave_web_search",
            {"query": query, "count": count, "search_lang": "en"},
        )
        return "\n".join([c.text for c in r.content])

    async def get_balance(self) -> int:
        r = await self.accounts.call_tool("get_balance_tool", {})
        return int(float(r.content[0].text))

    async def buy_at_price(self, symbol: str, shares: int, price: float) -> str:
        r = await self.accounts.call_tool(
            "buy_shares_at_price_tool",
            {"symbol": symbol, "shares": shares, "price": price},
        )
        return r.content[0].text

    async def report(self, limit: int = 10) -> str:
        rr = await self.accounts.read_resource(f"report://account/{limit}")
        return "\n".join([c.text for c in rr.contents])


def extract_headlines(brave_text: str, max_items: int = 5) -> list[str]:
    """
    Brave peut renvoyer:
      - JSON global {web:{results:[...]}}
      - plusieurs JSON dicts (une ligne par résultat)
      - une liste JSON
    On normalise en bullets: "- title (url)".
    """
    out: list[str] = []

    def add_item(title: str, url: str) -> None:
        t = (title or "").strip()
        u = (url or "").strip()
        if t or u:
            out.append(f"- {t} ({u})".strip())

    # 1) JSON global
    try:
        data = json.loads(brave_text)
        if isinstance(data, dict):
            web = data.get("web")
            if isinstance(web, dict):
                results = web.get("results", [])
                if isinstance(results, list):
                    for r in results[:max_items]:
                        if isinstance(r, dict):
                            add_item(r.get("title", ""), r.get("url", ""))
                    if out:
                        return out[:max_items]
    except Exception:
        pass

    # 2) JSON par ligne
    for line in brave_text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue

        if isinstance(obj, dict):
            add_item(obj.get("title", ""), obj.get("url", ""))
        elif isinstance(obj, list):
            for r in obj:
                if isinstance(r, dict):
                    add_item(r.get("title", ""), r.get("url", ""))

        if len(out) >= max_items:
            break

    if not out:
        t = brave_text.strip().replace("\r", "")
        return [t[:900] + ("..." if len(t) > 900 else "")]
    return out[:max_items]


# ============================================================
# 3) Agents “sources” (Research/Market/Accounts) + Printer
# ============================================================
class ResearchAgent(RoutedAgent):
    def __init__(self, name: str, stack: MCPStack, manager_id: AgentId):
        super().__init__(name)
        self.stack = stack
        self.manager_id = manager_id

    @message_handler
    async def on_research(self, message: ResearchRequest, ctx: MessageContext) -> None:
        try:
            raw = await self.stack.brave_search_raw(f"{message.symbol} stock news", message.count)
            headlines = extract_headlines(raw, message.count)
            await self.send_message(ResearchResult(message.symbol, True, headlines, None), self.manager_id)
        except Exception as e:
            await self.send_message(ResearchResult(message.symbol, False, [], str(e)), self.manager_id)


class MarketAgent(RoutedAgent):
    def __init__(self, name: str, stack: MCPStack, manager_id: AgentId):
        super().__init__(name)
        self.stack = stack
        self.manager_id = manager_id

    @message_handler
    async def on_price(self, message: PriceRequest, ctx: MessageContext) -> None:
        try:
            obj = await self.stack.get_market_price(message.symbol)
            if obj.get("ok"):
                await self.send_message(
                    PriceResult(message.symbol, True, float(obj["price"]), str(obj.get("source")), None),
                    self.manager_id,
                )
            else:
                await self.send_message(
                    PriceResult(message.symbol, False, None, None, str(obj.get("error", "unknown_error"))),
                    self.manager_id,
                )
        except Exception as e:
            await self.send_message(PriceResult(message.symbol, False, None, None, str(e)), self.manager_id)


class AccountsAgent(RoutedAgent):
    def __init__(self, name: str, stack: MCPStack, manager_id: AgentId):
        super().__init__(name)
        self.stack = stack
        self.manager_id = manager_id

    @message_handler
    async def on_balance(self, message: BalanceRequest, ctx: MessageContext) -> None:
        try:
            cash = await self.stack.get_balance()
            await self.send_message(BalanceResult(True, cash, None), self.manager_id)
        except Exception as e:
            await self.send_message(BalanceResult(False, 0, str(e)), self.manager_id)

    @message_handler
    async def on_execute_buy(self, message: ExecuteBuy, ctx: MessageContext) -> None:
        try:
            out = await self.stack.buy_at_price(message.symbol, message.shares, message.price)
            await self.send_message(TradeResult(True, out), self.manager_id)
        except Exception as e:
            await self.send_message(TradeResult(False, str(e)), self.manager_id)

    @message_handler
    async def on_report(self, message: ReportRequest, ctx: MessageContext) -> None:
        try:
            text = await self.stack.report(message.limit)
            await self.send_message(ReportResult(True, text), self.manager_id)
        except Exception as e:
            await self.send_message(ReportResult(False, str(e)), self.manager_id)


class PrinterAgent(RoutedAgent):
    @message_handler
    async def on_print(self, message: FinalAnswer, ctx: MessageContext) -> None:
        print("\n" + str(message.text) + "\n", flush=True)


# ============================================================
# 4) RiskAgent (décision déterministe)
# ============================================================
class RiskAgent(RoutedAgent):
    def __init__(self, name: str, min_cash_after: int, manager_id: AgentId):
        super().__init__(name)
        self.min_cash_after = min_cash_after
        self.manager_id = manager_id

    @message_handler
    async def on_decide(self, message: DecisionInputs, ctx: MessageContext) -> None:
        price_int = int(round(message.price))
        cost = price_int * int(message.shares)
        cash_after = int(message.cash) - cost

        if int(message.cash) < cost:
            decision = "HOLD"
            reason = f"Cash insuffisant: cash={message.cash} < cost={cost}."
        elif cash_after < self.min_cash_after:
            decision = "HOLD"
            reason = f"Garde-fou: cash_after={cash_after} < min_cash_after={self.min_cash_after}."
        else:
            decision = "BUY"
            reason = f"Cash OK: cash_after={cash_after} >= {self.min_cash_after}."

        out = RiskDecision(
            symbol=message.symbol,
            shares=message.shares,
            price=message.price,
            price_int=price_int,
            cost=cost,
            cash_now=message.cash,
            cash_after=cash_after,
            decision=decision,
            reason=reason,
            headlines=message.headlines[:5],
            execute=True,   # Manager décidera quoi faire avec execute/confirm réels
            confirm=True,   # idem
        )
        await self.send_message(out, self.manager_id)


# ============================================================
# 5) ExecutionAgent (confirmation + exécution + report)
# ============================================================
class ExecutionAgent(RoutedAgent):
    def __init__(self, name: str, manager_id: AgentId, accounts_id: AgentId):
        super().__init__(name)
        self.manager_id = manager_id
        self.accounts_id = accounts_id

    @message_handler
    async def on_execute(self, message: RiskDecision, ctx: MessageContext) -> None:
        # Exécuter seulement si BUY et execute=True
        if message.decision != "BUY" or not message.execute:
            await self.send_message(ReportRequest(10), self.accounts_id)
            return

        if message.confirm:
            ans = input("\nProceed with BUY? (y/n)> ").strip().lower()
            if ans != "y":
                await self.send_message(ReportRequest(10), self.accounts_id)
                return

        await self.send_message(ExecuteBuy(message.symbol, message.shares, message.price), self.accounts_id)


# ============================================================
# 6) ManagerAgent (orchestration pure)
# ============================================================
class ManagerAgent(RoutedAgent):
    def __init__(
        self,
        name: str,
        research_id: AgentId,
        market_id: AgentId,
        accounts_id: AgentId,
        risk_id: AgentId,
        exec_id: AgentId,
        printer_id: AgentId,
    ):
        super().__init__(name)
        self.research_id = research_id
        self.market_id = market_id
        self.accounts_id = accounts_id
        self.risk_id = risk_id
        self.exec_id = exec_id
        self.printer_id = printer_id

        self.symbol = None
        self.shares = 1
        self.execute = False
        self.confirm = False

        self._price = None
        self._source = None
        self._cash = None
        self._headlines = None

        self._done = False
        self._risk_sent = False

    @message_handler
    async def on_start(self, message: StartDecision, ctx: MessageContext) -> None:
        self.symbol = message.symbol.upper()
        self.shares = int(message.shares)
        self.execute = bool(message.execute)
        self.confirm = bool(message.confirm)

        self._price = None
        self._source = None
        self._cash = None
        self._headlines = None

        self._done = False
        self._risk_sent = False

        await self.send_message(PriceRequest(self.symbol), self.market_id)
        await self.send_message(ResearchRequest(self.symbol, 5), self.research_id)
        await self.send_message(BalanceRequest(), self.accounts_id)

    @message_handler
    async def on_price_result(self, message: PriceResult, ctx: MessageContext) -> None:
        if self._done or message.symbol != self.symbol:
            return
        if message.ok:
            self._price = float(message.price)
            self._source = message.source or "unknown"
        else:
            self._done = True
            await self.send_message(FinalAnswer(f"PRICE ERROR: {message.error}"), self.printer_id)
        await self._try_send_risk()

    @message_handler
    async def on_research_result(self, message: ResearchResult, ctx: MessageContext) -> None:
        if self._done or message.symbol != self.symbol:
            return
        self._headlines = message.headlines if message.ok else [f"- (research error) {message.error}"]
        await self._try_send_risk()

    @message_handler
    async def on_balance_result(self, message: BalanceResult, ctx: MessageContext) -> None:
        if self._done:
            return
        if message.ok:
            self._cash = int(message.cash)
        else:
            self._done = True
            await self.send_message(FinalAnswer(f"BALANCE ERROR: {message.error}"), self.printer_id)
        await self._try_send_risk()

    @message_handler
    async def on_risk_decision(self, message: RiskDecision, ctx: MessageContext) -> None:
        if self._done or message.symbol != self.symbol:
            return

        # 1) Print decision (lisible)
        lines = []
        lines.append("=== DECISION (RiskAgent) ===")
        lines.append(f"Symbol: {message.symbol}")
        lines.append(f"Market price: {message.price} (rounded={message.price_int}) | source={self._source}")
        lines.append(f"Shares: {message.shares} | Cost: {message.cost}")
        lines.append(f"Cash now: {message.cash_now} | Cash after: {message.cash_after}")
        lines.append(f"Decision: {message.decision}")
        lines.append(f"Reason: {message.reason}")
        lines.append("Top news:")
        lines.extend(message.headlines[:5])

        await self.send_message(FinalAnswer("\n".join(lines)), self.printer_id)

        # 2) Exécution : on injecte execute/confirm réels
        exec_msg = RiskDecision(
            symbol=message.symbol,
            shares=message.shares,
            price=message.price,
            price_int=message.price_int,
            cost=message.cost,
            cash_now=message.cash_now,
            cash_after=message.cash_after,
            decision=message.decision,
            reason=message.reason,
            headlines=message.headlines,
            execute=self.execute,
            confirm=self.confirm,
        )

        await self.send_message(exec_msg, self.exec_id)

    @message_handler
    async def on_trade_result(self, message: TradeResult, ctx: MessageContext) -> None:
        # Après trade, demander report
        await self.send_message(ReportRequest(10), self.accounts_id)

    @message_handler
    async def on_report_result(self, message: ReportResult, ctx: MessageContext) -> None:
        if self._done:
           self._done = True
        await self.send_message(FinalAnswer(message.text if message.ok else f"REPORT ERROR: {message.text}"), self.printer_id)

    async def _try_send_risk(self) -> None:
        if self._done or self._risk_sent:
            return
        if self._price is None or self._cash is None or self._headlines is None:
            return

        self._risk_sent = True
        inputs = DecisionInputs(
            symbol=self.symbol,
            shares=self.shares,
            price=float(self._price),
            price_source=str(self._source),
            cash=int(self._cash),
            headlines=list(self._headlines),
        )
        await self.send_message(inputs, self.risk_id)


# ============================================================
# 7) Main
# ============================================================
async def run(symbol: str, shares: int, execute: int, confirm: int):
    root = Path.cwd()
    accounts_dir = root / "servers" / "accounts"
    market_dir = root / "servers" / "market"

    brave_key = (os.getenv("BRAVE_API_KEY") or "").strip()
    if not brave_key:
        raise RuntimeError("BRAVE_API_KEY manquant. Lance: uv run --env-file .env python 01_trading_room_autogen_core.py ...")

    accounts_params = StdioServerParameters(
        command="bash",
        args=["-lc", f"cd {accounts_dir} && uv run python mcp_server_accounts.py"],
        env={"MCP_LOG_LEVEL": "WARNING"},
    )

    market_params = StdioServerParameters(
        command="bash",
        args=["-lc", f"cd {market_dir} && uv run --env-file {root / '.env'} python market_server.py"],
        env={"MCP_LOG_LEVEL": "WARNING"},
    )

    brave_params = StdioServerParameters(
        command="npx",
        args=["-y", "@brave/brave-search-mcp-server", "--transport", "stdio"],
        env={"BRAVE_API_KEY": brave_key, "MCP_LOG_LEVEL": "WARNING"},
    )

    async with stdio_client(accounts_params) as (ar, aw), stdio_client(market_params) as (mr, mw), stdio_client(brave_params) as (br, bw):
        async with ClientSession(ar, aw) as accounts, ClientSession(mr, mw) as market, ClientSession(br, bw) as brave:
            await accounts.initialize()
            await market.initialize()
            await brave.initialize()

            stack = MCPStack(accounts, market, brave)
            runtime = SingleThreadedAgentRuntime()

            manager_id = AgentId("manager", "001")
            research_id = AgentId("research", "001")
            market_id = AgentId("market", "001")
            accounts_id = AgentId("accounts", "001")
            risk_id = AgentId("risk", "001")
            exec_id = AgentId("exec", "001")
            printer_id = AgentId("printer", "001")

            await runtime.register_factory("research", lambda: ResearchAgent("research", stack, manager_id))
            await runtime.register_factory("market",   lambda: MarketAgent("market", stack, manager_id))
            await runtime.register_factory("accounts", lambda: AccountsAgent("accounts", stack, manager_id))
            await runtime.register_factory("printer",  lambda: PrinterAgent("printer"))

            await runtime.register_factory("risk", lambda: RiskAgent("risk", min_cash_after=2000, manager_id=manager_id))
            await runtime.register_factory("exec", lambda: ExecutionAgent("exec", manager_id=manager_id, accounts_id=accounts_id))

            await runtime.register_factory(
                "manager",
                lambda: ManagerAgent("manager", research_id, market_id, accounts_id, risk_id, exec_id, printer_id),
            )

            runtime.start()

            await runtime.send_message(
                StartDecision(symbol=symbol, shares=shares, execute=bool(execute), confirm=bool(confirm)),
                recipient=manager_id,
            )

            await runtime.stop_when_idle()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--shares", type=int, default=1)
    ap.add_argument("--execute", type=int, default=0)   # 0/1
    ap.add_argument("--confirm", type=int, default=0)   # 0/1
    args = ap.parse_args()

    asyncio.run(run(args.symbol, args.shares, args.execute, args.confirm))
