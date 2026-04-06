from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Tuple

from traces import DB_PATH, connect, ensure_schema, now_utc


def get_account(trader_name: str, db_path: Path = DB_PATH) -> Dict[str, object]:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT cash, holdings_json
            FROM traders
            WHERE name = ?
            """,
            (trader_name,),
        ).fetchone()

    if row is None:
        raise KeyError(f"Trader not found: {trader_name}")

    holdings = json.loads(row["holdings_json"] or "{}")
    holdings = {str(k): int(v) for k, v in holdings.items()}
    return {
        "cash": float(row["cash"]),
        "holdings": holdings,
    }


def set_account(
    trader_name: str,
    cash: float,
    holdings: Dict[str, int],
    db_path: Path = DB_PATH,
) -> Tuple[float, Dict[str, int]]:
    ensure_schema(db_path)
    holdings_clean = {str(k): int(v) for k, v in holdings.items() if int(v) > 0}

    with connect(db_path) as conn:
        conn.execute(
            """
            UPDATE traders
            SET cash = ?, holdings_json = ?, updated_at = ?
            WHERE name = ?
            """,
            (
                round(float(cash), 2),
                json.dumps(holdings_clean, ensure_ascii=False),
                now_utc(),
                trader_name,
            ),
        )
        conn.commit()

    return round(float(cash), 2), holdings_clean


def buy(
    trader_name: str,
    symbol: str,
    qty: int,
    price: float,
    db_path: Path = DB_PATH,
) -> Tuple[float, Dict[str, int]]:
    if qty <= 0:
        raise ValueError("qty must be > 0")

    account = get_account(trader_name, db_path=db_path)
    cash = float(account["cash"])
    holdings = dict(account["holdings"])

    cost = round(float(price) * int(qty), 2)
    if cash < cost:
        raise ValueError(
            f"Insufficient cash for {trader_name}: cash={cash}, cost={cost}"
        )

    cash -= cost
    holdings[symbol] = int(holdings.get(symbol, 0)) + int(qty)

    return set_account(trader_name, cash, holdings, db_path=db_path)


def sell(
    trader_name: str,
    symbol: str,
    qty: int,
    price: float,
    db_path: Path = DB_PATH,
) -> Tuple[float, Dict[str, int]]:
    if qty <= 0:
        raise ValueError("qty must be > 0")

    account = get_account(trader_name, db_path=db_path)
    cash = float(account["cash"])
    holdings = dict(account["holdings"])

    owned = int(holdings.get(symbol, 0))
    if owned < qty:
        raise ValueError(
            f"Insufficient shares for {trader_name}: owned={owned}, requested={qty}"
        )

    proceeds = round(float(price) * int(qty), 2)
    cash += proceeds
    holdings[symbol] = owned - int(qty)

    if holdings[symbol] <= 0:
        holdings.pop(symbol, None)

    return set_account(trader_name, cash, holdings, db_path=db_path)
