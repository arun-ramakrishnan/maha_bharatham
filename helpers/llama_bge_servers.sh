#!/usr/bin/env bash
# Manage the sanathanam bge-m3 Q8_0 embedding llama-server leg.
#
# Mirrors findata-graph's helpers/misc/llama_servers.sh shape, but is
# self-contained for this independent project. One leg:
#   - bge-m3 Q8_0 (:8734, models/bge-m3-q8_0.gguf) — 1024-d embeddings,
#     pooled mean, served via /v1/embeddings (OpenAI-compatible) and
#     /embedding.
#
# Usage:
#   helpers/llama_bge_servers.sh start   # launch detached (setsid), health-probe
#   helpers/llama_bge_servers.sh stop    # exact-PID TERM + port-free wait
#   helpers/llama_bge_servers.sh status  # process + port + health probe
#   helpers/llama_bge_servers.sh restart # stop then start
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
BIN="/home/arun/Research/findata-graph/models/llamacpp/bin/llama-server"
MODEL="$ROOT/models/bge-m3-q8_0.gguf"
PORT=8734
LOG="$ROOT/logs/bge-m3-server.log"
JEMALLOC=/usr/lib/x86_64-linux-gnu/libjemalloc.so.2
# Local venv python for the health probe (fall back to any python3).
PY="$ROOT/.venv/bin/python3"
[ -x "$PY" ] || PY=python3

mkdir -p "$ROOT/logs"

server_pid() { pgrep -f "^$BIN -m $MODEL.*port $PORT" || true; }

health() {
    # One-shot probe: identity + embedding dims. Retries up to 3×
    # (the server may be busy serving a large embed batch).
    local out code attempt
    code=unhealthy
    for attempt in 1 2 3; do
        out=$(curl -s --noproxy '*' --max-time 45 http://127.0.0.1:$PORT/v1/embeddings \
            -H "Content-Type: application/json" \
            -d '{"input":["अग्निमीळे पुरोहितं"]}' || true)
        code=$(echo "$out" | "$PY" -c "
import json, sys
try:
    d = json.load(sys.stdin)
    e = d['data'][0]['embedding']
    print(f'{len(e)}d')
except Exception:
    print('unhealthy')
" 2>/dev/null || echo unhealthy)
        [ "$code" != unhealthy ] && break
        sleep 5
    done
    echo "$code"
}

case "${1:-status}" in
    start)
        if server_pid | grep -q .; then
            echo "already running: $(server_pid)"
            exit 0
        fi
        setsid bash -c "
            LD_PRELOAD=$JEMALLOC MALLOC_CONF=background_thread:true,dirty_decay_ms:0,muzzy_decay_ms:0 \
            $BIN -m $MODEL --embeddings --pooling mean \
                 --host 127.0.0.1 --port $PORT \
                 -c 16384 -b 16384 -ub 16384 -np 2 -t 3 \
                 > $LOG 2>&1
        " </dev/null >/dev/null 2>&1 &
        for _ in $(seq 1 30); do
            if server_pid | grep -q .; then break; fi
            sleep 1
        done
        echo "started pid=$(server_pid) port=$PORT"
        sleep 2
        echo "health: $(health)"
        ;;
    stop)
        pid=$(server_pid)
        if [ -z "$pid" ]; then
            echo "not running"
            exit 0
        fi
        kill $pid
        for _ in $(seq 1 30); do
            if ! kill -0 $pid 2>/dev/null; then break; fi
            sleep 1
        done
        echo "stopped pid=$pid"
        ;;
    restart)
        "$0" stop
        "$0" start
        ;;
    status)
        pid=$(server_pid)
        if [ -z "$pid" ]; then
            echo "bge-m3 server: DOWN (port $PORT)"
            exit 1
        fi
        echo "bge-m3 server: UP pid=$pid port=$PORT"
        echo "health: $(health)"
        ;;
    *)
        echo "usage: $0 {start|stop|restart|status}"
        exit 2
        ;;
esac
