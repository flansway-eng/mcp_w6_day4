from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "day5_traders.db"


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def ensure_schema(db_path: Path = DB_PATH) -> None:
    with connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS traders (
                name TEXT PRIMARY KEY,
                model_label TEXT NOT NULL,
                strategy TEXT NOT NULL,
                cash REAL NOT NULL,
                holdings_json TEXT NOT NULL,
                last_decision TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trader_name TEXT NOT NULL,
                side TEXT NOT NULL,
                symbol TEXT NOT NULL,
                qty INTEGER NOT NULL,
                price REAL NOT NULL,
                note TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS portfolio_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trader_name TEXT NOT NULL,
                portfolio_value REAL NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS traces (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trader_name TEXT NOT NULL,
                event_type TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.commit()


def reset_all(db_path: Path = DB_PATH) -> None:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        conn.execute("DELETE FROM trades")
        conn.execute("DELETE FROM portfolio_history")
        conn.execute("DELETE FROM traces")
        conn.execute("DELETE FROM traders")
        conn.commit()


def upsert_trader_state(
    name: str,
    model_label: str,
    strategy: str,
    cash: float,
    holdings: Dict[str, int],
    last_decision: str,
    db_path: Path = DB_PATH,
) -> None:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO traders (name, model_label, strategy, cash, holdings_json, last_decision, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                model_label=excluded.model_label,
                strategy=excluded.strategy,
                cash=excluded.cash,
                holdings_json=excluded.holdings_json,
                last_decision=excluded.last_decision,
                updated_at=excluded.updated_at
            """,
            (
                name,
                model_label,
                strategy,
                round(float(cash), 2),
                json.dumps(holdings, ensure_ascii=False),
                last_decision,
                now_utc(),
            ),
        )
        conn.commit()


def write_trace(trader_name: str, event_type: str, message: str, db_path: Path = DB_PATH) -> None:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO traces (trader_name, event_type, message, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (trader_name, event_type, message, now_utc()),
        )
        conn.commit()


def insert_trade(
    trader_name: str,
    side: str,
    symbol: str,
    qty: int,
    price: float,
    note: str,
    db_path: Path = DB_PATH,
) -> None:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO trades (trader_name, side, symbol, qty, price, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (trader_name, side, symbol, int(qty), round(float(price), 2), note, now_utc()),
        )
        conn.commit()


def insert_portfolio_snapshot(trader_name: str, portfolio_value: float, db_path: Path = DB_PATH) -> None:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO portfolio_history (trader_name, portfolio_value, created_at)
            VALUES (?, ?, ?)
            """,
            (trader_name, round(float(portfolio_value), 2), now_utc()),
        )
        conn.commit()


def list_traders(db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT name, model_label, strategy, cash, holdings_json, last_decision, updated_at
            FROM traders
            ORDER BY name
            """
        ).fetchall()

    traders: List[Dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["holdings"] = json.loads(item["holdings_json"] or "{}")
        traders.append(item)
    return traders


def get_trader(name: str, db_path: Path = DB_PATH) -> Dict[str, Any]:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT name, model_label, strategy, cash, holdings_json, last_decision, updated_at
            FROM traders
            WHERE name = ?
            """,
            (name,),
        ).fetchone()

    if row is None:
        raise KeyError(f"Trader not found: {name}")

    item = dict(row)
    item["holdings"] = json.loads(item["holdings_json"] or "{}")
    return item


def recent_trades(limit: int = 20, db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT trader_name, side, symbol, qty, price, note, created_at
            FROM trades
            ORDER BY id DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
    return [dict(r) for r in rows]


def recent_traces(limit: int = 50, db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT trader_name, event_type, message, created_at
            FROM traces
            ORDER BY id DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
    return [dict(r) for r in rows]


def history_for_trader(name: str, limit: int = 50, db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    ensure_schema(db_path)
    with connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT trader_name, portfolio_value, created_at
            FROM portfolio_history
            WHERE trader_name = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (name, int(limit)),
        ).fetchall()
    return [dict(r) for r in rows]
