from __future__ import annotations

from pathlib import Path
import sys

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
MARKET_DIR = ROOT_DIR / "servers" / "market"

load_dotenv(ROOT_DIR / ".env", override=False)

if str(MARKET_DIR) not in sys.path:
    sys.path.insert(0, str(MARKET_DIR))

from market import get_share_price_auto  # type: ignore


def get_market_price(symbol: str) -> dict:
    """
    Wrapper stable pour le Jour 5.
    Retour attendu :
      {"ok": True, "symbol": "...", "price": float, "source": "..."}
      ou {"ok": False, "symbol": "...", "error": "..."}
    """
    return get_share_price_auto(symbol)
