#!/usr/bin/env bash
set -euo pipefail

TARGET="${TS_TARGET:-}"
PROTO="${TS_PROTO:-udp}"
PORT="${TS_PORT:-443}"
TIMEOUT="${TS_TIMEOUT:-25}"
PING_HOST="${TS_PING_HOST:-1.1.1.1}"

cleanup() {
  windscribe-cli disconnect >/dev/null 2>&1 || true
}
trap cleanup EXIT

if [ -n "${WINDSCRIBE_USERNAME:-}" ] && [ -n "${WINDSCRIBE_PASSWORD:-}" ]; then
  expect -c '
    spawn windscribe-cli login
    expect "Username:" { send -- "$env(WINDSCRIBE_USERNAME)\r" }
    expect "Password:" { send -- "$env(WINDSCRIBE_PASSWORD)\r" }
    expect eof
  ' >/dev/null 2>&1 || true
fi

START_TS=$(date +%s.%N)
if ! timeout "$((TIMEOUT + 10))" windscribe-cli connect -n "$TARGET" "${PROTO}:${PORT}" >/tmp/ws.out 2>&1; then
  echo "STATUS=FAILURE"
  echo "REASON=connect_timeout"
  exit 0
fi

if PING_OUT=$(ping -c 4 -W 2 -- "$PING_HOST" 2>/dev/null); then
  AVG=$(printf "%s\n" "$PING_OUT" | awk -F'/' '/rtt|round-trip/ {print $5}')
  LOSS=$(printf "%s\n" "$PING_OUT" | grep -oE '[0-9]+(\.[0-9]+)?% packet loss' | grep -oE '^[0-9]+(\.[0-9]+)?' || echo "0")
  END_TS=$(date +%s.%N)
  DUR=$(awk "BEGIN {printf \"%.2f\", $END_TS - $START_TS}")
  echo "STATUS=SUCCESS"
  echo "PING=${AVG:-0}"
  echo "LOSS=${LOSS:-0}"
  echo "DURATION=${DUR:-0}"
else
  echo "STATUS=DROPPED"
  echo "REASON=tunnel_dropped"
fi
