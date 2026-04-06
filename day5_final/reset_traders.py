from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

from traces import DB_PATH, ensure_schema, insert_portfolio_snapshot, reset_all, upsert_trader_state

BASE_DIR = Path(__file__).resolve().parent


TRADER_STRATEGIES = {
    "Warren": "Value investing long terme, priorité à la qualité, discipline et faible rotation.",
    "George": "Macro agressif, conviction forte, rotation plus élevée, opportuniste.",
    "Ray": "Approche systématique et macro fondée sur des principes, diversification disciplinée.",
    "Cathy": "Innovation de rupture, croissance, ETF/technologie, tolérance au risque plus forte.",
}

MANY_MODELS = {
    "Warren": "gpt-4.1-mini",
    "George": "deepseek-chat",
    "Ray": "gemini-2.5-flash",
    "Cathy": "grok-3-mini",
}

SINGLE_MODEL = "gpt-4.1-mini"


def as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def main() -> None:
    load_dotenv(override=True)
    load_dotenv(BASE_DIR / ".env.sample", override=False)

    use_many_models = as_bool(os.getenv("USE_MANY_MODELS"), default=True)

    reset_all(DB_PATH)
    ensure_schema(DB_PATH)

    for trader_name, strategy in TRADER_STRATEGIES.items():
        model_label = MANY_MODELS[trader_name] if use_many_models else SINGLE_MODEL
        upsert_trader_state(
            name=trader_name,
            model_label=model_label,
            strategy=strategy,
            cash=10000.0,
            holdings={},
            last_decision="RESET",
            db_path=DB_PATH,
        )
        insert_portfolio_snapshot(trader_name=trader_name, portfolio_value=10000.0, db_path=DB_PATH)

    print("RESET_OK")
    print(f"Database: {DB_PATH}")
    print(f"USE_MANY_MODELS={use_many_models}")


if __name__ == "__main__":
    main()
