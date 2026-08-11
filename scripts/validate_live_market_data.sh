#!/bin/sh
set -eu

base_url=${TRADEROS_BASE_URL:-http://127.0.0.1:5173}
username=${TRADEROS_SMOKE_USERNAME:-admin}
password=${TRADEROS_SMOKE_PASSWORD:-password}
symbols=${TRADEROS_MARKET_VALIDATION_SYMBOLS:-"000001 600519 920510 588060"}
periods=${TRADEROS_MARKET_VALIDATION_PERIODS:-"5m 15m 2h 1d"}

work_dir=$(mktemp -d "${TMPDIR:-/tmp}/traderos-market-validation.XXXXXX")
trap 'rm -rf "$work_dir"' EXIT

command -v jq >/dev/null 2>&1 || {
  echo "FAILED: jq is required" >&2
  exit 1
}

curl --fail --silent --show-error --connect-timeout 3 --max-time 15 \
  -H 'Content-Type: application/json' \
  -d "{\"username\":\"$username\",\"password\":\"$password\"}" \
  "$base_url/api/v1/auth/login" > "$work_dir/login.json"
token=$(jq -er '.data.accessToken' "$work_dir/login.json")

failures=0
warnings=0

warn() {
  warnings=$((warnings + 1))
  echo "WARN: $1"
}

fail() {
  failures=$((failures + 1))
  echo "FAIL: $1" >&2
}

request() {
  url=$1
  output=$2
  if ! curl --fail --silent --show-error --connect-timeout 3 --max-time 90 \
    -H "Authorization: Bearer $token" "$url" > "$output"; then
    return 1
  fi
  jq -e '.code == "OK" and .data != null' "$output" >/dev/null
}

for symbol in $symbols; do
  quote_file="$work_dir/$symbol-quote.json"
  if ! request "$base_url/api/v1/market-data/$symbol/quote" "$quote_file"; then
    fail "$symbol quote request"
    continue
  fi
  if ! jq -e '
    .data.data.price > 0 and
    .data.data.volume >= 0 and
    .data.data.amount >= 0 and
    (.data.data.observedAt | type == "string") and
    (.data.evidence.source | length > 0) and
    (.data.quality.overall >= 0 and .data.quality.overall <= 1)
  ' "$quote_file" >/dev/null; then
    fail "$symbol quote contract or numeric constraints"
  else
    source=$(jq -r '.data.evidence.source' "$quote_file")
    price=$(jq -r '.data.data.price' "$quote_file")
    echo "PASS: $symbol quote source=$source price=$price"
  fi
  if [ "$(jq -r '.data.evidence.fallbackUsed' "$quote_file")" = "true" ]; then
    warn "$symbol quote uses fallback provider"
  fi
  if [ "$(jq -r '.data.quality.decisionAllowed' "$quote_file")" != "true" ]; then
    warn "$symbol quote is not allowed for strategy decisions"
  fi

  for period in $periods; do
    kline_file="$work_dir/$symbol-$period.json"
    if ! request "$base_url/api/v1/market-data/$symbol/klines?period=$period&limit=60" \
      "$kline_file"; then
      fail "$symbol $period request"
      continue
    fi
    if ! jq -e '
      (.data.data | length) > 0 and
      ([.data.data[] |
        ((.open | tonumber) > 0 and (.close | tonumber) > 0 and
         (.high | tonumber) >= (.open | tonumber) and
         (.high | tonumber) >= (.close | tonumber) and
         (.low | tonumber) <= (.open | tonumber) and
         (.low | tonumber) <= (.close | tonumber) and
         (.low | tonumber) > 0 and .volume >= 0)] | all) and
      ([.data.data[].timestamp] == ([.data.data[].timestamp] | sort)) and
      (.data.evidence.source | length > 0) and
      (.data.quality.overall >= 0 and .data.quality.overall <= 1)
    ' "$kline_file" >/dev/null; then
      fail "$symbol $period contract, OHLCV constraints or timestamp order"
    else
      source=$(jq -r '.data.evidence.source' "$kline_file")
      count=$(jq -r '.data.data | length' "$kline_file")
      echo "PASS: $symbol $period source=$source bars=$count"
    fi
    if [ "$(jq -r '.data.evidence.stale' "$kline_file")" = "true" ]; then
      warn "$symbol $period is stale"
    fi
    if [ "$(jq -r '.data.quality.decisionAllowed' "$kline_file")" != "true" ]; then
      warn "$symbol $period is not allowed for strategy decisions"
    fi
  done
done

echo "Live market-data validation finished: failures=$failures warnings=$warnings"
test "$failures" -eq 0
