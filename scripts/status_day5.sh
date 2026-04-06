#!/usr/bin/env bash
cd "$(dirname "$0")/.."

echo "=== ENGINE STATUS ==="
if [ -f .pids/day5_engine.pid ]; then
  PID=$(cat .pids/day5_engine.pid)
  if ps -p "$PID" >/dev/null 2>&1; then
    echo "RUNNING PID=$PID"
  else
    echo "STOPPED (stale pid file: $PID)"
  fi
else
  echo "NO PID FILE"
fi

echo
echo "=== UI STATUS ==="
if [ -f .pids/day5_ui.pid ]; then
  PID=$(cat .pids/day5_ui.pid)
  if ps -p "$PID" >/dev/null 2>&1; then
    echo "RUNNING PID=$PID"
  else
    echo "STOPPED (stale pid file: $PID)"
  fi
else
  echo "NO PID FILE"
fi

echo
echo "=== UI URL ==="
grep -Eo 'http://127\.0\.0\.1:[0-9]+' logs/day5_ui.log 2>/dev/null | tail -n 1 || echo "URL non encore détectée"

echo
echo "=== LAST ENGINE LOG ==="
tail -n 10 logs/day5_engine.log 2>/dev/null || true

echo
echo "=== LAST UI LOG ==="
tail -n 10 logs/day5_ui.log 2>/dev/null || true
