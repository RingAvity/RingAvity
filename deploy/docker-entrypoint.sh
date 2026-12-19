#!/bin/sh
set -e
DATA_ROOT="${DATA_ROOT:-/app/data}"
DATABASE_PATH="${DATABASE_PATH:-$DATA_ROOT/db/main.sqlite}"
mkdir -p "$(dirname "$DATABASE_PATH")" "$DATA_ROOT/artifacts" "$DATA_ROOT/cache" "$DATA_ROOT/runs" "$DATA_ROOT/tmp"

if [ ! -f "$DATABASE_PATH" ] && [ -f "/app/data/demo/ringavity_demo.sqlite" ]; then
  echo "[ringavity] Initializing database from bundled CC-BY 4.0 demo KB -> $DATABASE_PATH"
  cp /app/data/demo/ringavity_demo.sqlite "$DATABASE_PATH"
fi

exec "$@"
