import logging
logging.getLogger().setLevel(logging.WARNING)
from mcp.server.fastmcp import FastMCP
from accounts_core import get_balance, list_holdings, buy_shares, sell_shares, list_transactions, account_report, buy_shares_at_price
import os
os.environ["MCP_LOG_LEVEL"] = "WARNING"
mcp = FastMCP("accounts-server")

@mcp.tool()
def get_balance_tool() -> int:
    return get_balance()

@mcp.tool()
def list_holdings_tool() -> dict:
    return list_holdings()

@mcp.tool()
def buy_shares_tool(symbol: str, shares: int) -> dict:
    return buy_shares(symbol, shares)

@mcp.tool()
def sell_shares_tool(symbol: str, shares: int) -> dict:
    return sell_shares(symbol, shares)


@mcp.resource("report://account")
def account_report_resource() -> str:
    """Human-readable account report."""
    return account_report(5)


@mcp.resource("report://account/{limit}")
def account_report_resource_limit(limit: str) -> str:
    """Human-readable account report with configurable transaction limit."""
    try:
        n = max(1, min(50, int(limit)))
    except Exception:
        n = 5
    return account_report(n)

@mcp.tool()
def list_transactions_tool(limit: int = 20) -> list[dict]:
    return list_transactions(limit)


@mcp.tool()
def buy_shares_at_price_tool(symbol: str, shares: int, price: float) -> dict:
    """Buy shares using a price provided by the host (market price)."""
    return buy_shares_at_price(symbol, shares, price)

if __name__ == "__main__":
    mcp.run()
