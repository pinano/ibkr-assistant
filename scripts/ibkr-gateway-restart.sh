#!/bin/bash
set -euo pipefail

# ==============================================================================
# IBKR Gateway & Services Daily Clean Restart
# ==============================================================================
# Restarts IBKR gateways and downstream services daily to ensure fresh session
# tokens, preventing stale authentication token errors after IBKR server resets.
#
# Usage: ibkr-gateway-restart.sh [gateway_container ...]
#   With no arguments it restarts ONLY the gateway of the stack this script
#   belongs to (PROJECT_NAME from the sibling .env). Pass container names to
#   override. A lock file prevents concurrent runs (both twin stacks schedule
#   this script at the same time).
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_FILE="${LOG_FILE:-$SCRIPT_DIR/ibkr-gateway-restart.log}"

# Simple size-based rotation: keep one previous generation under 1 MB.
if [ -f "$LOG_FILE" ] && [ "$(stat -c%s "$LOG_FILE" 2>/dev/null || echo 0)" -gt 1048576 ]; then
    mv -f "$LOG_FILE" "$LOG_FILE.1"
fi
exec >> "$LOG_FILE" 2>&1

# Serialize concurrent runs (both twin stacks schedule this at the same hour).
exec 9>"${LOCK_FILE:-/tmp/ibkr-gateway-restart.lock}"
if ! flock -n 9; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Another restart run is in progress, exiting."
    exit 0
fi

echo "================================================================="
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting daily IBKR clean restart"
echo "================================================================="

# Detect gateway containers if not passed as arguments
if [ "$#" -gt 0 ]; then
    GATEWAY_CONTAINERS=("$@")
else
    # Default scope: this stack's gateway only, derived from the sibling .env
    # (twin stacks 009/010 each schedule their own run; restarting every
    # gateway on the host from both runs at once caused interleaved restarts).
    if [ -z "${PROJECT_NAME:-}" ] && [ -f "$SCRIPT_DIR/../.env" ]; then
        PROJECT_NAME="$(grep -E '^PROJECT_NAME=' "$SCRIPT_DIR/../.env" | head -1 | cut -d= -f2 | tr -d '"' || true)"
    fi
    if [ -n "${PROJECT_NAME:-}" ] && docker ps --format '{{.Names}}' | grep -qx "$PROJECT_NAME-gateway"; then
        GATEWAY_CONTAINERS=("$PROJECT_NAME-gateway")
    else
        # Fallback: all running gateways (e.g. standalone deployments)
        mapfile -t GATEWAY_CONTAINERS < <(docker ps --format '{{.Names}}' | grep -E 'gateway$' || true)
    fi
fi

if [ ${#GATEWAY_CONTAINERS[@]} -eq 0 ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] No gateway containers found to restart."
    exit 0
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Restarting gateway containers: ${GATEWAY_CONTAINERS[*]}..."
docker restart "${GATEWAY_CONTAINERS[@]}"

# Wait for gateways to open their API port. Prefers IB_PORT from the
# container environment (shipped default 4003); falls back to the classic
# 4001 live / 4002 paper ports when the container does not export it.
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Waiting for gateways to open their API port (socket open, login may still be pending 2FA)..."
FAILED=0
for gw in "${GATEWAY_CONTAINERS[@]}"; do
    READY=0
    for i in {1..30}; do
        if docker exec "$gw" bash -c 'PORT=${IB_PORT:-$([ "$TRADING_MODE" = "paper" ] && echo 4002 || echo 4001)}; < /dev/tcp/localhost/$PORT' 2>/dev/null; then
            echo "[$(date '+%Y-%m-%d %H:%M:%S')] Container $gw API port is open (took ~ $((i * 2))s)."
            READY=1
            break
        fi
        sleep 2
    done
    if [ "$READY" -ne 1 ]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] ERROR: $gw timed out waiting for API port. Downstream services may come up disconnected."
        FAILED=1
    fi
done

# Restart associated API and Bot containers for clean connection pools
# Derive project prefixes from gateway names (e.g. 'ib1-gateway' -> 'ib1-api', 'ib1-bot')
DOWNSTREAM_CONTAINERS=()
for gw in "${GATEWAY_CONTAINERS[@]}"; do
    PREFIX="${gw%-gateway}"
    for svc in api bot; do
        CONTAINER="${PREFIX}-${svc}"
        if docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER"; then
            DOWNSTREAM_CONTAINERS+=("$CONTAINER")
        fi
    done
done

if [ ${#DOWNSTREAM_CONTAINERS[@]} -gt 0 ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Restarting downstream services: ${DOWNSTREAM_CONTAINERS[*]}..."
    docker restart "${DOWNSTREAM_CONTAINERS[@]}"
fi

if [ "$FAILED" -ne 1 ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] IBKR daily restart finished successfully."
else
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] IBKR daily restart finished with ERRORS (see log above)."
    exit 1
fi
