import sqlite3
from pathlib import Path
from datetime import datetime

DB = Path("accounts.db")

# prix fixe pour TD (simple)
PRICES = {
    "AMZN": 100,
    "AAPL": 50,
    "MSFT": 80,
}

def _con():
    return sqlite3.connect(DB)

def get_balance() -> int:
    con = _con()
    cur = con.cursor()
    cur.execute("SELECT cash FROM account WHERE id=1")
    cash = int(cur.fetchone()[0])
    con.close()
    return cash

def list_holdings() -> dict:
    con = _con()
    cur = con.cursor()
    cur.execute("SELECT symbol, shares FROM holdings ORDER BY symbol")
    rows = cur.fetchall()
    con.close()
    return {sym: int(sh) for sym, sh in rows}

def _add_tx(action: str, symbol: str, shares: int, price: int, delta_cash: int) -> None:
    con = _con()
    cur = con.cursor()
    cur.execute("""
        INSERT INTO transactions(ts, action, symbol, shares, price, delta_cash)
        VALUES(?,?,?,?,?,?)
    """, (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), action, symbol, shares, price, delta_cash))
    con.commit()
    con.close()

def list_transactions(limit: int = 20) -> list[dict]:
    con = _con()
    cur = con.cursor()
    cur.execute("""
        SELECT ts, action, symbol, shares, price, delta_cash
        FROM transactions
        ORDER BY id DESC
        LIMIT ?
    """, (int(limit),))
    rows = cur.fetchall()
    con.close()
    return [
        {"ts": ts, "action": a, "symbol": s, "shares": int(sh), "price": int(p), "delta_cash": int(dc)}
        for (ts, a, s, sh, p, dc) in rows
    ]

def buy_shares(symbol: str, shares: int) -> dict:
    symbol = symbol.upper().strip()
    shares = int(shares)
    if symbol not in PRICES:
        return {"ok": False, "error": "unknown_symbol", "symbol": symbol}

    price = PRICES[symbol]
    cost = price * shares

    cash = get_balance()
    if cash < cost:
        return {"ok": False, "error": "insufficient_cash", "cash": cash, "cost": cost}

    con = _con()
    cur = con.cursor()

    # update cash
    cur.execute("UPDATE account SET cash = cash - ? WHERE id=1", (cost,))

    # upsert holdings
    cur.execute("SELECT shares FROM holdings WHERE symbol=?", (symbol,))
    row = cur.fetchone()
    if row:
        cur.execute("UPDATE holdings SET shares = shares + ? WHERE symbol=?", (shares, symbol))
    else:
        cur.execute("INSERT INTO holdings(symbol, shares) VALUES(?,?)", (symbol, shares))

    con.commit()
    con.close()

    _add_tx("BUY", symbol, shares, price, -cost)

    return {"ok": True, "symbol": symbol, "shares": shares, "price": price, "cash": get_balance(), "holdings": list_holdings()}

def sell_shares(symbol: str, shares: int) -> dict:
    symbol = symbol.upper().strip()
    shares = int(shares)
    if symbol not in PRICES:
        return {"ok": False, "error": "unknown_symbol", "symbol": symbol}

    con = _con()
    cur = con.cursor()
    cur.execute("SELECT shares FROM holdings WHERE symbol=?", (symbol,))
    row = cur.fetchone()
    owned = int(row[0]) if row else 0
    if owned < shares:
        con.close()
        return {"ok": False, "error": "insufficient_shares", "owned": owned, "sell": shares}

    price = PRICES[symbol]
    gain = price * shares

    # update holdings
    cur.execute("UPDATE holdings SET shares = shares - ? WHERE symbol=?", (shares, symbol))
    # cleanup 0
    cur.execute("DELETE FROM holdings WHERE symbol=? AND shares <= 0", (symbol,))

    # update cash
    cur.execute("UPDATE account SET cash = cash + ? WHERE id=1", (gain,))

    con.commit()
    con.close()

    _add_tx("SELL", symbol, shares, price, +gain)

    return {"ok": True, "symbol": symbol, "shares": shares, "price": price, "cash": get_balance(), "holdings": list_holdings()}

def account_report(limit: int = 5) -> str:
    cash = get_balance()
    holdings = list_holdings()
    tx = list_transactions(limit)

    lines = []
    lines.append("=== ACCOUNT REPORT ===")
    lines.append(f"Cash: {cash}")
    lines.append("Holdings:")
    if holdings:
        for sym, sh in holdings.items():
            lines.append(f"- {sym}: {sh}")
    else:
        lines.append("- (none)")

    lines.append(f"Last {limit} transactions:")
    if tx:
        for t in tx:
            lines.append(f"- {t['ts']} | {t['action']} {t['symbol']} x{t['shares']} @ {t['price']} | delta_cash={t['delta_cash']}")
    else:
        lines.append("- (none)")

    return "\n".join(lines)


def buy_shares_at_price(symbol: str, shares: int, price: float) -> dict:
    """
    Variante 'prix marché' : le prix est fourni par le host (Market MCP).
    IMPORTANT (TD novice) : on arrondit le prix en entier pour rester cohérent
    avec notre DB (price INTEGER, cash INTEGER).
    """
    symbol = symbol.upper().strip()
    shares = int(shares)
    price_int = int(round(float(price)))
    if shares <= 0 or price_int <= 0:
        return {"ok": False, "error": "invalid_inputs", "symbol": symbol, "shares": shares, "price": price}

    cost = price_int * shares

    cash = get_balance()
    if cash < cost:
        return {"ok": False, "error": "insufficient_cash", "cash": cash, "cost": cost, "price": price_int}

    con = _con()
    cur = con.cursor()

    # update cash
    cur.execute("UPDATE account SET cash = cash - ? WHERE id=1", (cost,))

    # upsert holdings
    cur.execute("SELECT shares FROM holdings WHERE symbol=?", (symbol,))
    row = cur.fetchone()
    if row:
        cur.execute("UPDATE holdings SET shares = shares + ? WHERE symbol=?", (shares, symbol))
    else:
        cur.execute("INSERT INTO holdings(symbol, shares) VALUES(?,?)", (symbol, shares))

    con.commit()
    con.close()

    _add_tx("BUY_MKT", symbol, shares, price_int, -cost)

    return {
        "ok": True,
        "symbol": symbol,
        "shares": shares,
        "price": price_int,
        "cash": get_balance(),
        "holdings": list_holdings(),
    }
