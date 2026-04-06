from __future__ import annotations

import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv

from reset_traders import MANY_MODELS, SINGLE_MODEL, TRADER_STRATEGIES
from traces import DB_PATH, ensure_schema, write_trace
from traders import Trader

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(override=True)
load_dotenv(BASE_DIR / ".env.sample", override=False)


def as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def run_interval_seconds() -> int:
    seconds = os.getenv("RUN_EVERY_N_SECONDS")
    if seconds and seconds.strip().isdigit():
        return max(5, int(seconds.strip()))
    minutes = int(os.getenv("RUN_EVERY_N_MINUTES", "60"))
    return max(60, minutes * 60)


def build_traders() -> list[Trader]:
    use_many_models = as_bool(os.getenv("USE_MANY_MODELS"), default=True)
    traders: list[Trader] = []
    for name, strategy in TRADER_STRATEGIES.items():
        model_label = MANY_MODELS[name] if use_many_models else SINGLE_MODEL
        traders.append(Trader(name=name, model_label=model_label, strategy=strategy))
    return traders


async def run_forever() -> None:
    ensure_schema(DB_PATH)
    traders = build_traders()
    interval = run_interval_seconds()

    print(f"DAY5_TRADING_FLOOR_START | db={DB_PATH}")
    print(f"RUN_INTERVAL_SECONDS={interval}")
    print(f"TRADERS={[t.name for t in traders]}")

    while True:
        write_trace("SYSTEM", "cycle", "Starting trader cycle", db_path=DB_PATH)
        await asyncio.gather(*(trader.run_cycle(DB_PATH) for trader in traders))
        write_trace("SYSTEM", "cycle", f"Sleeping {interval} seconds", db_path=DB_PATH)
        await asyncio.sleep(interval)


def main() -> None:
    asyncio.run(run_forever())


if __name__ == "__main__":
    main()
