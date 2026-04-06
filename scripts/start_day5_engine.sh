#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."
source .venv/bin/activate

if [ -f .pids/day5_engine.pid ] && ps -p "$(cat .pids/day5_engine.pid)" >/dev/null 2>&1; then
  echo "ENGINE_ALREADY_RUNNING PID=$(cat .pids/day5_engine.pid)"
  exit 0
fi

nohup uv run python day5_final/trading_floor.py > logs/day5_engine.log 2>&1 &
echo $! > .pids/day5_engine.pid
sleep 2
echo "ENGINE_STARTED PID=$(cat .pids/day5_engine.pid)"
tail -n 20 logs/day5_engine.log || true
