#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8000}"
echo "Starting EventScout on http://0.0.0.0:${PORT} ..."
exec python3 -m uvicorn backend.main:app --host 0.0.0.0 --port "${PORT}"
