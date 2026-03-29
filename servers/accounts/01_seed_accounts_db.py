import sqlite3
from pathlib import Path

DB = Path("accounts.db")

def main():
    if DB.exists():
        DB.unlink()

    con = sqlite3.connect(DB)
    cur = con.cursor()

    # Table: account (1 seul compte pour le TD)
    cur.execute("""
        CREATE TABLE account (
            id INTEGER PRIMARY KEY,
            cash INTEGER NOT NULL
        )
    """)

    # Table: holdings (positions)
    cur.execute("""
        CREATE TABLE holdings (
            symbol TEXT PRIMARY KEY,
            shares INTEGER NOT NULL
        )
    """)

    # Table: transactions (journal)
    cur.execute("""
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            action TEXT NOT NULL,
            symbol TEXT NOT NULL,
            shares INTEGER NOT NULL,
            price INTEGER NOT NULL,
            delta_cash INTEGER NOT NULL
        )
    """)

    # Initial state: 10 000 (unité simple)
    cur.execute("INSERT INTO account(id, cash) VALUES(1, 10000)")

    con.commit()
    con.close()
    print("OK: seeded accounts.db with cash=10000")

if __name__ == "__main__":
    main()
