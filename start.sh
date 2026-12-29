#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

if [ ! -d ".venv" ]; then
  echo "Error: .venv not found in $DIR"
  exit 1
fi

PORT="${PORT:-8780}"
HOST="${HOST:-127.0.0.1}"

echo "Caption-da → http://${HOST}:${PORT}"
if [ -t 1 ] && command -v open >/dev/null 2>&1; then
  (sleep 1.0 && open "http://${HOST}:${PORT}") &
fi

exec ".venv/bin/python" -m uvicorn app.main:app --host "$HOST" --port "$PORT" --log-level info
