#!/usr/bin/env bash
cd "$(dirname "$0")/.."

for name in day5_engine day5_ui; do
  PID_FILE=".pids/${name}.pid"
  if [ -f "$PID_FILE" ]; then
    PID=$(cat "$PID_FILE")
    if ps -p "$PID" >/dev/null 2>&1; then
      kill "$PID" || true
      sleep 1
      if ps -p "$PID" >/dev/null 2>&1; then
        kill -9 "$PID" || true
      fi
      echo "STOPPED $name PID=$PID"
    else
      echo "ALREADY_STOPPED $name PID=$PID"
    fi
    rm -f "$PID_FILE"
  else
    echo "NO_PID_FILE $name"
  fi
done
