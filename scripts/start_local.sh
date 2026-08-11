#!/bin/sh
set -eu

repo_dir=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
cd "$repo_dir"

if [ ! -f .env ]; then
  echo "Missing .env. Copy .env.example to .env and replace every YOUR_* placeholder." >&2
  exit 2
fi

if grep -q 'YOUR_.*_HERE' .env; then
  echo ".env still contains YOUR_* placeholders. Replace them before starting TraderOS." >&2
  exit 2
fi

docker compose up --build --detach --wait
"$repo_dir/scripts/smoke_test.sh"

echo "TraderOS is ready at http://127.0.0.1:5173"
