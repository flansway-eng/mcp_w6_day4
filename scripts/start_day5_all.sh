#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."

bash scripts/reset_day5.sh
bash scripts/start_day5_engine.sh
bash scripts/start_day5_ui.sh

echo
echo "=== DAY5 STARTED ==="
echo "Engine log : logs/day5_engine.log"
echo "UI log     : logs/day5_ui.log"
grep -Eo 'http://127\.0\.0\.1:[0-9]+' logs/day5_ui.log | tail -n 1 || true
