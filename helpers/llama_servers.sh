#!/usr/bin/env bash
# Start/stop/status for the sanathanam llama-server legs (generic, leg-table
# driven). Replaces the single-leg llama_bge_servers.sh (2026-12-10) so both
# embedding legs share one mechanism:
#
#   - bge      bge-m3 Q8_0 (:8734, models/bge-m3-q8_0.gguf) — 1024-d, the
#              production embedder (sana_fresh / embed_alt default).
#   - granite  granite-embedding-97M-multilingual-r2 Q8_0 (:8735, symlinked
#              from findata-graph models/ like the shared binary) — 384-d,
#              the A/B trial leg (embed_alt.py --port 8735 --column
#              embedding_granite; make eval judges).
#
# Shape mirrors findata-graph's helpers/misc/llama_servers.sh (kernel-truth
# port holders, log rotation, setsid detach) plus the bge script's dims-
# asserting health probe. Server flags live HERE (per-leg), not in the
# Makefile — the make targets are thin delegations.
#
# Usage:
#   helpers/llama_servers.sh start [leg ...]   # default: all legs
#   helpers/llama_servers.sh stop [leg ...]    # default: all legs
#   helpers/llama_servers.sh status [leg ...]  # default: all legs
#   helpers/llama_servers.sh restart [leg ...]
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
BIN="${LLAMA_BIN:-/home/arun/Research/findata-graph/models/llamacpp/bin/llama-server}"
JEMALLOC=/usr/lib/x86_64-linux-gnu/libjemalloc.so.2
# Local venv python for the health probe (fall back to any python3).
PY="$ROOT/.venv/bin/python3"
[ -x "$PY" ] || PY=python3

# leg spec: "name port model gguf dims"
LEGS=(
    "bge 8734 $ROOT/models/bge-m3-q8_0.gguf 1024"
    "granite 8735 /home/arun/Research/findata-graph/models/granite-embedding-97M-multilingual-r2-Q8_0.gguf 384"
)

resolve_leg() {  # $1=leg name -> appends its full spec to SPECS_OUT
    local spec name
    for spec in "${LEGS[@]}"; do
        name="${spec%% *}"
        if [ "$name" = "$1" ]; then
            SPECS_OUT+=("$spec")
            return 0
        fi
    done
    echo "unknown leg: $1 (known: bge granite)" >&2
    return 1
}

resolve_legs() {  # $@ = leg names or empty -> SPECS_OUT[] gets the specs
    SPECS_OUT=()
    if [ $# -eq 0 ]; then
        SPECS_OUT=("${LEGS[@]}")
    else
        local spec
        for spec in "$@"; do resolve_leg "$spec"; done
    fi
}

server_pid() {  # $1=port — binary-anchored so wrapper cmdlines never match
    pgrep -f "^$BIN -m .*--port $1" 2>/dev/null || true
}

holders_of_port() {  # kernel truth: pids actually holding the listen socket
    # NOTE: trailing `|| true` is load-bearing under set -euo pipefail —
    # a no-match grep exits 1 and would kill the caller mid-loop.
    ss -ltnp 2>/dev/null | grep -E ":$1( |$)" | grep -oE "pid=[0-9]+" | cut -d= -f2 | sort -u | tr '\n' ' ' || true
}

wait_port_free() {  # $1=port, $2=deadline seconds
    local port=$1 deadline=$2 i=0
    while ss -ltn 2>/dev/null | grep -q ":$port"; do
        i=$((i + 1))
        if [ "$i" -ge "$deadline" ]; then return 1; fi
        sleep 1
    done
    return 0
}

wait_health_200() {  # $1=port, $2=deadline seconds — /health liveness only
    local port=$1 deadline=$2 i=0 code=""
    while [ "$i" -lt "$deadline" ]; do
        code=$(curl -s --noproxy '*' -o /dev/null -w "%{http_code}" \
            "http://127.0.0.1:$port/health" 2>/dev/null || true)
        if [ "$code" = "200" ]; then return 0; fi
        i=$((i + 1))
        sleep 2
    done
    return 1
}

health_dims() {  # $1=port $2=expected dims -> echoes "Nd ok" | "Nd MISMATCH" | "unhealthy"
    # Retries up to 3x (the server may be busy serving a large embed batch).
    local port=$1 want=$2 out dims attempt ok
    for attempt in 1 2 3; do
        out=$(curl -s --noproxy '*' --max-time 45 "http://127.0.0.1:$port/v1/embeddings" \
            -H "Content-Type: application/json" \
            -d '{"input":["अग्निमीळे पुरोहितं"]}' || true)
        dims=$(echo "$out" | "$PY" -c "
import json, sys
try:
    d = json.load(sys.stdin)
    print(len(d['data'][0]['embedding']))
except Exception:
    print('none')
" 2>/dev/null || echo none)
        if [ "$dims" != none ]; then
            if [ "$dims" = "$want" ]; then
                echo "${dims}d ok"
            else
                echo "${dims}d MISMATCH (expected ${want}d — wrong model on port?)"
            fi
            return 0
        fi
        sleep 5
    done
    echo "unhealthy"
}

do_start() {  # $@ = leg specs
    local spec name port model dims held log
    for spec in "$@"; do
        # shellcheck disable=SC2086
        set -- $spec
        name=$1 port=$2 model=$3 dims=$4
        if [ ! -f "$model" ]; then
            echo "$name: model missing: $model — symlink/copy it into models/ first" >&2
            return 1
        fi
        # Source of truth is the BOUND PORT: after a stop, the wrappers
        # linger briefly while holding no socket. Free = start; bound = skip.
        held=$(holders_of_port "$port")
        if [ -n "${held// /}" ]; then
            echo "$name :$port already bound (pid ${held}) — skipping (stop first to restart)"
            continue
        fi
        log="$ROOT/logs/${name}-server.log"
        mkdir -p "$ROOT/logs"
        if [ -f "$log" ]; then mv -f "$log" "$log.prev"; fi
        echo "starting $name (:$port, $dims, log $log) ..."
        setsid bash -c "
            LD_PRELOAD=$JEMALLOC MALLOC_CONF=background_thread:true,dirty_decay_ms:0,muzzy_decay_ms:0 \
            $BIN -m $model --embeddings --pooling mean \
                 --host 127.0.0.1 --port $port \
                 -c 16384 -b 16384 -ub 16384 -np 2 -t 3 \
                 > $log 2>&1
        " </dev/null >/dev/null 2>&1 &
        if ! wait_health_200 "$port" 60; then
            echo "$name failed to reach health in ~120s — see $log" >&2
            return 1
        fi
        echo "$name healthy (:$port $(health_dims "$port" "$dims"))"
    done
}

do_stop() {  # $@ = leg specs
    local spec name port pids failed=0
    for spec in "$@"; do
        # shellcheck disable=SC2086
        set -- $spec
        name=$1 port=$2
        pids=$(holders_of_port "$port")
        if [ -z "${pids// /}" ]; then
            echo "$name :$port not running"
            continue
        fi
        echo "stopping $name :$port (pid ${pids})"
        # A PID race must not abort the sweep; the port-free wait is the verdict.
        # shellcheck disable=SC2086
        kill $pids || true
        if ! wait_port_free "$port" 15; then
            echo "$name :$port still bound after 15s — kill -KILL $(holders_of_port "$port")" >&2
            failed=1
        fi
    done
    return $failed
}

do_status() {  # $@ = leg specs
    local spec name port model dims pids h rc=0
    for spec in "$@"; do
        # shellcheck disable=SC2086
        set -- $spec
        name=$1 port=$2 model=$3 dims=$4
        pids=$(server_pid "$port")
        h=$(health_dims "$port" "$dims")
        [ "$h" = unhealthy ] && rc=1
        printf "%-8s :%-5s pids=[%s] %s\n" "$name" "$port" "${pids:-none}" "$h"
    done
    return $rc
}

case "${1:-status}" in
    start)   shift; resolve_legs "$@"; do_start "${SPECS_OUT[@]}" ;;
    stop)    shift; resolve_legs "$@"; do_stop "${SPECS_OUT[@]}" ;;
    status)  shift; resolve_legs "$@"; do_status "${SPECS_OUT[@]}" ;;
    restart) shift; resolve_legs "$@"; do_stop "${SPECS_OUT[@]}"; do_start "${SPECS_OUT[@]}" ;;
    *) echo "usage: $0 {start|stop|status|restart} [bge|granite ...]" >&2; exit 2 ;;
esac
