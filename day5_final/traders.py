from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple

from dotenv import load_dotenv

from accounts_multi import buy, get_account, sell
from market_bridge import get_market_price
from traces import (
    DB_PATH,
    insert_portfolio_snapshot,
    insert_trade,
    upsert_trader_state,
    write_trace,
)

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(override=True)
load_dotenv(BASE_DIR / ".env.sample", override=False)

BASE_PRICES = {
    "AAPL": 195.0,
    "MSFT": 425.0,
    "NVDA": 910.0,
    "AMD": 175.0,
    "QCOM": 170.0,
    "GOOG": 165.0,
    "IBIT": 43.0,
}

WATCHLISTS = {
    "Warren": ["AAPL", "MSFT", "GOOG", "NVDA"],
    "George": ["AMD", "QCOM", "NVDA", "AAPL"],
    "Ray": ["MSFT", "AAPL", "GOOG", "IBIT"],
    "Cathy": ["NVDA", "AMD", "IBIT", "GOOG"],
}

STYLE_NOTES = {
    "Warren": "value/quality",
    "George": "macro/aggressive",
    "Ray": "systematic/macro",
    "Cathy": "innovation/growth",
}


def simulated_price(symbol: str) -> float:
    base = BASE_PRICES[symbol]
    minute_bucket = int(time.time() // 60)
    phase = (abs(hash(symbol)) % 19) / 7.0
    drift = math.sin((minute_bucket / 3.0) + phase) * 0.018
    price = base * (1.0 + drift)
    return round(price, 2)


def resolve_price(symbol: str) -> Tuple[float, str]:
    result = get_market_price(symbol)
    if isinstance(result, dict) and result.get("ok") is True and isinstance(result.get("price"), (int, float)):
        return round(float(result["price"]), 2), str(result.get("source") or "market_bridge")
    return simulated_price(symbol), "simulated_fallback"


def portfolio_value(cash: float, holdings: Dict[str, int]) -> float:
    total = float(cash)
    for symbol, qty in holdings.items():
        px, _ = resolve_price(symbol)
        total += px * int(qty)
    return round(total, 2)


def safe_qty(holdings: Dict[str, int], symbol: str) -> int:
    return int(holdings.get(symbol, 0))


@dataclass
class Trader:
    name: str
    model_label: str
    strategy: str

    async def run_cycle(self, db_path: Path = DB_PATH) -> None:
        account = get_account(self.name, db_path=db_path)
        cash = float(account["cash"])
        holdings: Dict[str, int] = dict(account["holdings"])

        watchlist = WATCHLISTS[self.name]
        minute_bucket = int(time.time() // 60)
        rng = random.Random(f"{self.name}-{minute_bucket}")
        symbol = watchlist[minute_bucket % len(watchlist)]
        price, price_source = resolve_price(symbol)

        qty_owned = safe_qty(holdings, symbol)
        style_bias = {
            "Warren": 0.58,
            "George": 0.70,
            "Ray": 0.52,
            "Cathy": 0.66,
        }[self.name]

        signal = math.sin((minute_bucket / 2.0) + (abs(hash(self.name + symbol)) % 17))
        buy_score = style_bias + (0.20 * signal)
        sell_score = (1.0 - style_bias) + (-0.18 * signal)

        qty = 1
        if self.name in {"George", "Cathy"}:
            qty = rng.choice([1, 2, 3])
        elif self.name == "Ray":
            qty = rng.choice([1, 2])
        else:
            qty = 1

        write_trace(
            self.name,
            "trace_start",
            f"Cycle start | style={STYLE_NOTES[self.name]} | model={self.model_label}",
            db_path=db_path,
        )
        write_trace(
            self.name,
            "research",
            f"Observed {symbol} at {price:.2f} | source={price_source}",
            db_path=db_path,
        )

        action = "HOLD"
        note = "No trade."

        if buy_score > 0.62 and cash >= price * qty:
            action = "BUY"
            cash, holdings = buy(self.name, symbol, qty, price, db_path=db_path)
            note = f"Bought {qty} {symbol} at {price:.2f} | source={price_source}"
            insert_trade(self.name, "BUY", symbol, qty, price, note, db_path=db_path)
            write_trace(self.name, "decision", f"BUY decision on {symbol} x{qty}", db_path=db_path)
            write_trace(self.name, "execution", note, db_path=db_path)

        elif sell_score > 0.55 and qty_owned > 0:
            sell_qty = min(qty_owned, qty)
            action = "SELL"
            cash, holdings = sell(self.name, symbol, sell_qty, price, db_path=db_path)
            note = f"Sold {sell_qty} {symbol} at {price:.2f} | source={price_source}"
            insert_trade(self.name, "SELL", symbol, sell_qty, price, note, db_path=db_path)
            write_trace(self.name, "decision", f"SELL decision on {symbol} x{sell_qty}", db_path=db_path)
            write_trace(self.name, "execution", note, db_path=db_path)

        else:
            note = f"HOLD on {symbol} at {price:.2f} | source={price_source}"
            write_trace(self.name, "decision", note, db_path=db_path)

        value = portfolio_value(cash, holdings)
        last_decision = f"{action} | {note} | portfolio={value:.2f}"

        upsert_trader_state(
            name=self.name,
            model_label=self.model_label,
            strategy=self.strategy,
            cash=cash,
            holdings=holdings,
            last_decision=last_decision,
            db_path=db_path,
        )
        insert_portfolio_snapshot(self.name, value, db_path=db_path)
        write_trace(self.name, "trace_end", last_decision, db_path=db_path)
