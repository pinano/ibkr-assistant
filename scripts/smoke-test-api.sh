#!/bin/bash
# Live smoke test for all IBKR API endpoints.
#
# Usage:
#   scripts/smoke-test-api.sh [BASE_URL]
#
# BASE_URL defaults to https://${PROJECT_NAME}.pinano.org (derived from .env,
# so the same script works for ib1 and ib2). The API key is read from .env
# and is never printed. Exits non-zero if any check fails.
#
# The offline pytest suite covers pure business logic only; this script
# exercises the deployed HTTP surface: routing, auth gating, the Traefik
# chain and response shapes. Run it after every deploy.

set -u

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

if [ ! -f "$ROOT_DIR/.env" ]; then
    echo "ERROR: .env not found at $ROOT_DIR/.env"
    exit 1
fi

get_env() {
    grep -E "^$1=" "$ROOT_DIR/.env" | head -n1 | cut -d= -f2- | tr -d "\"'"
}

API_KEY="$(get_env API_KEY)"
PROJECT_NAME="$(get_env PROJECT_NAME)"
BASE_URL="${1:-https://${PROJECT_NAME:-ib1}.pinano.org}"

if [ -z "$API_KEY" ]; then
    echo "ERROR: API_KEY not set in .env"
    exit 1
fi

BODY_FILE="$(mktemp)"
trap 'rm -f "$BODY_FILE"' EXIT

PASS=0
FAIL=0
HTTP_CODE="000"

# request <path-with-query> [auth: yes|no] [max_time]
# Sets HTTP_CODE and leaves the body in BODY_FILE.
request() {
    local path="$1" auth="${2:-no}" max_time="${3:-30}"
    if [ "$auth" = "yes" ]; then
        HTTP_CODE=$(curl -s -o "$BODY_FILE" -w '%{http_code}' --max-time "$max_time" \
            -H "X-API-Key: $API_KEY" "$BASE_URL/$path" 2>/dev/null)
    else
        HTTP_CODE=$(curl -s -o "$BODY_FILE" -w '%{http_code}' --max-time "$max_time" \
            "$BASE_URL/$path" 2>/dev/null)
    fi
}

json_ok() {
    python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$BODY_FILE" 2>/dev/null
}

# report <ok:0|1> <label> <detail>
report() {
    if [ "$1" -eq 0 ]; then
        PASS=$((PASS + 1))
        printf '  \033[32mOK  \033[0m %-34s %s\n' "$2" "$3"
    else
        FAIL=$((FAIL + 1))
        printf '  \033[31mFAIL\033[0m %-34s %s\n' "$2" "$3"
    fi
}

# expect <label> <expected_code>
expect() {
    if [ "$HTTP_CODE" = "$2" ]; then
        report 0 "$1" "(HTTP $HTTP_CODE)"
    else
        report 1 "$1" "(expected $2, got $HTTP_CODE: $(head -c 100 "$BODY_FILE" 2>/dev/null))"
    fi
}

echo "IBKR API smoke test -> $BASE_URL"
echo "------------------------------------------------------------------"

# 1. Public health endpoint
request "health"
ok=0
[ "$HTTP_CODE" = "200" ] || ok=1
json_ok || ok=1
report $ok "GET /health (public)" "(HTTP $HTTP_CODE)"

# 2. Interactive docs must stay disabled (security fix regression check)
request "docs"
expect "GET /docs disabled" 404
request "openapi.json"
expect "GET /openapi.json disabled" 404

# 3. Auth gating: protected endpoint without key must be 403
request "account/summary"
expect "Auth gate (no key -> 403)" 403

# 4. Account endpoints (gateway-backed, read-only)
request "account/summary" yes
ok=0
[ "$HTTP_CODE" = "200" ] || ok=1
json_ok || ok=1
report $ok "GET /account/summary" "(HTTP $HTTP_CODE)"

request "account/positions" yes
ok=0
[ "$HTTP_CODE" = "200" ] || ok=1
json_ok || ok=1
report $ok "GET /account/positions" "(HTTP $HTTP_CODE)"

request "account/currencies" yes
ok=0
[ "$HTTP_CODE" = "200" ] || ok=1
json_ok || ok=1
report $ok "GET /account/currencies" "(HTTP $HTTP_CODE)"

request "account/orders" yes
ok=0
[ "$HTTP_CODE" = "200" ] || ok=1
json_ok || ok=1
report $ok "GET /account/orders" "(HTTP $HTTP_CODE)"

request "account/trades" yes 60
ok=0
[ "$HTTP_CODE" = "200" ] || ok=1
json_ok || ok=1
report $ok "GET /account/trades" "(HTTP $HTTP_CODE)"

# 5. Contract search
request "contract/search?symbol=AAPL" yes 30
expect "GET /contract/search" 200

# 6. Market snapshot (prints resolved price for eyeball check)
request "market/snapshot/AAPL" yes 40
PRICE=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("price"))' "$BODY_FILE" 2>/dev/null)
ok=0
[ "$HTTP_CODE" = "200" ] || ok=1
report $ok "GET /market/snapshot/AAPL" "(HTTP $HTTP_CODE, price=$PRICE)"

# 7. Option chain -> derive expiry and ATM strike for the next checks
request "options/chain/AAPL" yes 40
ok=0
[ "$HTTP_CODE" = "200" ] || ok=1
json_ok || ok=1
report $ok "GET /options/chain/AAPL" "(HTTP $HTTP_CODE)"

EXPIRY=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[0]["expirations"][0])' "$BODY_FILE" 2>/dev/null)
ATM_STRIKE=$(python3 -c '
import json, sys
chains = json.load(open(sys.argv[1]))
price = float(sys.argv[2])
strikes = sorted({s for c in chains for s in (c.get("strikes") or [])})
best = min(strikes, key=lambda s: abs(s - price)) if strikes else None
print(best if best is not None else "")
' "$BODY_FILE" "$PRICE" 2>/dev/null)

if [ -n "$EXPIRY" ] && [ -n "$ATM_STRIKE" ]; then
    # 8. Single-option greeks (CBOE when open, IBKR delayed otherwise)
    request "option/greeks?underlying=AAPL&expiry=$EXPIRY&strike=$ATM_STRIKE&right=C" yes 45
    expect "GET /option/greeks ($EXPIRY $ATM_STRIKE C)" 200

    # 9. Chain quotes (small window to keep the request light)
    request "options/chain/AAPL/quotes?expiry=$EXPIRY&strikes_count=2" yes 60
    ok=0
    [ "$HTTP_CODE" = "200" ] || ok=1
    json_ok || ok=1
    report $ok "GET /options/chain/quotes" "(HTTP $HTTP_CODE, expiry=$EXPIRY)"
else
    report 1 "Option chain data" "(could not derive expiry/strike — skipping greeks and quotes)"
fi

# 10. Portfolio greeks aggregation (positions + snapshot cache, no gateway data)
request "options/portfolio-greeks" yes 30
ok=0
[ "$HTTP_CODE" = "200" ] || ok=1
json_ok || ok=1
report $ok "GET /options/portfolio-greeks" "(HTTP $HTTP_CODE)"

# 11. Expiry warnings for short options (empty on quiet days, but must be JSON)
request "options/expiry-warnings" yes 30
ok=0
[ "$HTTP_CODE" = "200" ] || ok=1
json_ok || ok=1
report $ok "GET /options/expiry-warnings" "(HTTP $HTTP_CODE)"

echo "------------------------------------------------------------------"
echo "Result: $PASS passed, $FAIL failed"

if [ "$FAIL" -eq 0 ]; then
    exit 0
fi
exit 1
