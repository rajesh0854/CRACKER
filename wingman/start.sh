#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# CRACKER Unified Wingman Hub Launcher
# Usage:
#   ./wingman/start.sh              Start Wingman Hub locally (LAN HTTP)
#   ./wingman/start.sh --ssl        Start Wingman Hub with local self-signed HTTPS
#   ./wingman/start.sh --tunnel     Start Wingman Hub + public HTTPS tunnel (cloudflared / localtunnel)
#   ./wingman/start.sh --reload     Start with uvicorn auto-reload for development
# ==============================================================================

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
ROOT_DIR="$( cd "$DIR/.." && pwd )"
cd "$DIR"

ENABLE_TUNNEL=0
SERVER_ARGS=()

for arg in "$@"; do
    if [ "$arg" = "--tunnel" ]; then
        ENABLE_TUNNEL=1
    else
        SERVER_ARGS+=("$arg")
    fi
done

echo "=================================================="
echo " 🔥 CRACKER — Wingman Hub & Mission Control"
if [ "$ENABLE_TUNNEL" -eq 1 ]; then
    echo " 🌐 Public HTTPS Tunnel Mode Enabled"
fi
echo "=================================================="

# Prefer wingman/.venv, fall back to root .venv if present
if [ -x "$DIR/.venv/bin/python3" ]; then
    PYTHON_BIN="$DIR/.venv/bin/python3"
elif [ -x "$ROOT_DIR/.venv/bin/python3" ]; then
    PYTHON_BIN="$ROOT_DIR/.venv/bin/python3"
else
    echo "Virtual environment not found. Running wingman/install.sh first..."
    "$DIR/install.sh"
    PYTHON_BIN="$DIR/.venv/bin/python3"
fi

# Terminate any existing instance holding port 8420 or DuckDB
EXISTING_PID=$(lsof -ti :8420 2>/dev/null || true)
if [ -n "$EXISTING_PID" ]; then
    echo "Stopping existing CRACKER instance on port 8420 (PID $EXISTING_PID)..."
    kill -9 $EXISTING_PID 2>/dev/null || true
    sleep 0.5
fi

DUCKDB_PID=$(lsof -ti "$DIR/data/cracker.duckdb" 2>/dev/null || true)
if [ -n "$DUCKDB_PID" ]; then
    echo "Releasing stale DuckDB lock (PID $DUCKDB_PID)..."
    kill -9 $DUCKDB_PID 2>/dev/null || true
    sleep 0.5
fi

# Build web frontend if dist does not exist
if [ ! -d "$DIR/web/dist" ]; then
    echo "Building Wingman web frontend..."
    (cd "$DIR/web" && npm run build)
fi

if [ "$ENABLE_TUNNEL" -eq 0 ]; then
    echo "Starting Wingman Hub Server..."
    exec "$PYTHON_BIN" -m server.main ${SERVER_ARGS[@]+"${SERVER_ARGS[@]}"}
fi

# Tunnel mode: run Wingman Hub in background and expose via Cloudflare / localtunnel in one managed lifecycle
PORT=8420
SERVER_PID=""

cleanup() {
    local code=$?
    trap - EXIT INT TERM
    if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
        kill "$SERVER_PID" 2>/dev/null || true
    fi
    wait 2>/dev/null || true
    exit "$code"
}
trap cleanup EXIT INT TERM

echo "Starting Wingman Hub Server on port $PORT..."
"$PYTHON_BIN" -m server.main ${SERVER_ARGS[@]+"${SERVER_ARGS[@]}"} &
SERVER_PID=$!

# Wait until port 8420 is ready
for _ in $(seq 1 40); do
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        echo "❌ Wingman Hub exited unexpectedly."
        exit 1
    fi
    if "$PYTHON_BIN" -c "import socket; s=socket.socket(); rc=s.connect_ex(('127.0.0.1', $PORT)); s.close(); raise SystemExit(rc)" 2>/dev/null; then
        break
    fi
    sleep 0.25
done

if command -v cloudflared >/dev/null 2>&1; then
    echo "Starting Cloudflare Quick Tunnel on port $PORT..."
    cloudflared tunnel --url "http://127.0.0.1:$PORT"
elif command -v npx >/dev/null 2>&1; then
    echo "Starting localtunnel via npx on port $PORT..."
    npx -y localtunnel --port "$PORT"
else
    echo "❌ Neither 'cloudflared' nor 'npx' was found. Install cloudflared or Node.js for --tunnel mode."
    exit 1
fi
