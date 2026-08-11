#!/bin/sh
set -eu

base_url=${TRADEROS_BASE_URL:-http://127.0.0.1:5173}
backend_url=${TRADEROS_BACKEND_URL:-http://127.0.0.1:8080}
quant_url=${TRADEROS_QUANT_URL:-http://127.0.0.1:8000}
username=${TRADEROS_SMOKE_USERNAME:-admin}
password=${TRADEROS_SMOKE_PASSWORD:-password}

work_dir=$(mktemp -d "${TMPDIR:-/tmp}/traderos-smoke.XXXXXX")
trap 'rm -rf "$work_dir"' EXIT

request() {
  label=$1
  url=$2
  output=$3
  shift 3
  if ! curl --fail --silent --show-error --connect-timeout 3 --max-time 15 \
    "$@" "$url" > "$output"; then
    echo "FAILED: $label ($url)" >&2
    exit 1
  fi
  echo "PASS: $label"
}

request "frontend health" "$base_url/healthz" "$work_dir/frontend.txt"
request "backend health" "$backend_url/actuator/health" "$work_dir/backend.json"
request "quant service health" "$quant_url/health" "$work_dir/quant.json"
request "backend login through frontend proxy" "$base_url/api/v1/auth/login" "$work_dir/login.json" \
  -H 'Content-Type: application/json' \
  -c "$work_dir/cookies.txt" \
  -d "{\"username\":\"$username\",\"password\":\"$password\"}"

token=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["data"]["accessToken"])' "$work_dir/login.json")
if [ -z "$token" ]; then
  echo "FAILED: login response did not contain an access token" >&2
  exit 1
fi

request "authenticated stock query" "$base_url/api/v1/stocks?keyword=000001" "$work_dir/stocks.json" \
  -H "Authorization: Bearer $token"

request "refresh token rotation" "$base_url/api/v1/auth/refresh" "$work_dir/refresh.json" \
  -X POST -b "$work_dir/cookies.txt" -c "$work_dir/cookies.txt"
token=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["data"]["accessToken"])' "$work_dir/refresh.json")
request "query with refreshed access token" "$base_url/api/v1/stocks?keyword=000001" "$work_dir/refreshed-stocks.json" \
  -H "Authorization: Bearer $token"

if [ "${TRADEROS_SMOKE_CHECK_MARKET_DATA:-false}" = "true" ]; then
  request "optional live quote" "$base_url/api/v1/market-data/000001/quote" "$work_dir/quote.json" \
    -H "Authorization: Bearer $token"
fi

request "logout and refresh-token revocation" "$base_url/api/v1/auth/logout" "$work_dir/logout.json" \
  -X POST -b "$work_dir/cookies.txt" -c "$work_dir/cookies.txt"

echo "TraderOS smoke test passed."
