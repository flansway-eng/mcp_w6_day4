from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from market import get_share_price_auto

load_dotenv()

mcp = FastMCP("market_server")

@mcp.tool()
def get_share_price_tool(symbol: str) -> dict:
    """
    Retourne un dict:
      {"ok": true, "symbol": "...", "price": <float>, "source": "..."}
      ou {"ok": false, "error": "..."}
    """
    return get_share_price_auto(symbol)

if __name__ == "__main__":
    mcp.run()
