#!/usr/bin/env bash
# In-container Vast.ai idle auto-pause watchdog.
# Pauses (stops) this Vast.ai instance via Vast.ai API if GPU + REST API + video scripts
# have no activity for IDLE_TIMEOUT_MINUTES (default: 60), saving GPU cost while keeping
# downloaded models on disk for instant resume. (The local Lumina Studio reaper destroys
# any instance that remains paused for > 8 hours.)

set -u

IDLE_LIMIT_MIN="${IDLE_TIMEOUT_MINUTES:-60}"
CHECK_INTERVAL_SEC="${IDLE_CHECK_INTERVAL_SEC:-60}"
GPU_THRESHOLD="${IDLE_GPU_THRESHOLD:-5}"
API_KEY="${VAST_API_KEY:-${CONTAINER_API_KEY:-}}"
API_BASE="${VAST_API_BASE_URL:-https://console.vast.ai/api/v0}"
LOG_FILE="/workspace/idle_watchdog.log"

# Extract numeric Vast.ai instance ID from VAST_CONTAINERLABEL (e.g. "C.66284616" -> "66284616")
INSTANCE_ID="${VAST_INSTANCE_ID:-}"
if [ -z "$INSTANCE_ID" ] && [ -n "${VAST_CONTAINERLABEL:-}" ]; then
    INSTANCE_ID="${VAST_CONTAINERLABEL#C.}"
fi

log() {
    echo "[$(date -u '+%Y-%m-%d %H:%M:%S UTC')] $*" >> "$LOG_FILE"
}

if [ "$IDLE_LIMIT_MIN" -le 0 ] 2>/dev/null; then
    log "Idle watchdog disabled (IDLE_TIMEOUT_MINUTES=$IDLE_LIMIT_MIN)."
    exit 0
fi

if [ -z "$INSTANCE_ID" ] || [ -z "$API_KEY" ]; then
    log "Idle watchdog cannot start: missing INSTANCE_ID ('$INSTANCE_ID') or VAST_API_KEY."
    exit 0
fi

IDLE_LIMIT_SEC=$((IDLE_LIMIT_MIN * 60))
IDLE_SEC=0
log "Started idle watchdog for instance $INSTANCE_ID (timeout=${IDLE_LIMIT_MIN}m, check every ${CHECK_INTERVAL_SEC}s)."

while true; do
    sleep "$CHECK_INTERVAL_SEC"

    IS_ACTIVE=0
    REASON=""

    # 1) Check GPU utilization
    GPU_UTIL=$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits 2>/dev/null | head -n 1 | tr -dc '0-9')
    if [ -n "$GPU_UTIL" ] && [ "$GPU_UTIL" -ge "$GPU_THRESHOLD" ]; then
        IS_ACTIVE=1
        REASON="GPU=${GPU_UTIL}%"
    fi

    # 2) Check active video/setup processes
    if [ "$IS_ACTIVE" -eq 0 ] && pgrep -f 'test_video_gen|run_ltx25|ltx_pipelines|remote_setup|run_style_benchmark' >/dev/null 2>&1; then
        IS_ACTIVE=1
        REASON="video process running"
    fi

    # 3) Check local REST API queue/running jobs (port 8080)
    if [ "$IS_ACTIVE" -eq 0 ]; then
        API_JOBS=$(curl -sf --max-time 3 http://127.0.0.1:8080/jobs 2>/dev/null || true)
        if echo "$API_JOBS" | grep -qE '"status"\s*:\s*"(queued|running)"'; then
            IS_ACTIVE=1
            REASON="API job queued/running"
        fi
    fi

    if [ "$IS_ACTIVE" -eq 1 ]; then
        if [ "$IDLE_SEC" -gt 0 ]; then
            log "Activity detected ($REASON); resetting idle timer."
        fi
        IDLE_SEC=0
    else
        IDLE_SEC=$((IDLE_SEC + CHECK_INTERVAL_SEC))
        log "Idle for $((IDLE_SEC / 60))/${IDLE_LIMIT_MIN} min."
        if [ "$IDLE_SEC" -ge "$IDLE_LIMIT_SEC" ]; then
            log "Idle limit reached (${IDLE_LIMIT_MIN}m). Pausing (stopping) instance $INSTANCE_ID..."
            curl -s -X PUT \
                -H "Authorization: Bearer ${API_KEY}" \
                -H "Content-Type: application/json" \
                -d '{"state":"stopped"}' \
                "${API_BASE}/instances/${INSTANCE_ID}/" >> "$LOG_FILE" 2>&1 || true
            exit 0
        fi
    fi
done
