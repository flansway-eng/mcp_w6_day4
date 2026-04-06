#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."
source .venv/bin/activate

if [ -f .pids/day5_ui.pid ] && ps -p "$(cat .pids/day5_ui.pid)" >/dev/null 2>&1; then
  echo "UI_ALREADY_RUNNING PID=$(cat .pids/day5_ui.pid)"
  exit 0
fi

nohup uv run python day5_final/app.py > logs/day5_ui.log 2>&1 &
echo $! > .pids/day5_ui.pid
sleep 3
echo "UI_STARTED PID=$(cat .pids/day5_ui.pid)"
tail -n 20 logs/day5_ui.log || true
