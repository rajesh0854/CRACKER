#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# CRACKER — Unified Wingman Hub Manager (macOS & Ubuntu)
# Interactive Menu: ./wingman.sh
# Direct CLI:       ./wingman.sh [setup|start|stop|status|restart|help] [--tunnel] [--reload]
# SSL (HTTPS/WSS) is enabled by default.
# ==============================================================================

ROOT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
WINGMAN_DIR="$ROOT_DIR/wingman"
DATA_DIR="$WINGMAN_DIR/data"
PID_FILE="$DATA_DIR/wingman.pid"
LOG_FILE="$DATA_DIR/wingman.log"
PORT=8420
OS_NAME="$(uname -s)"

# Auto-add nvm Node.js to PATH if present and node/npm not already found
if ! command -v npm >/dev/null 2>&1 && [ -d "$HOME/.nvm/versions/node" ]; then
    NVM_BIN_DIR="$(ls -d "$HOME/.nvm/versions/node"/*/bin 2>/dev/null | tail -n 1 || true)"
    if [ -n "$NVM_BIN_DIR" ]; then
        export PATH="$NVM_BIN_DIR:$PATH"
    fi
fi

resolve_python() {
    if [ -x "$WINGMAN_DIR/.venv/bin/python3" ]; then
        echo "$WINGMAN_DIR/.venv/bin/python3"
    elif [ -x "$ROOT_DIR/.venv/bin/python3" ]; then
        echo "$ROOT_DIR/.venv/bin/python3"
    else
        echo ""
    fi
}

is_running() {
    if [ -f "$PID_FILE" ]; then
        local pid
        pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            return 0
        fi
    fi
    return 1
}

cmd_help() {
    echo "=================================================="
    echo " 📘 CRACKER Wingman Hub — Help & Requirements"
    echo "=================================================="
    echo "Detected OS: $OS_NAME"
    echo ""
    echo "Required Tools:"
    if command -v python3 >/dev/null 2>&1; then
        echo "  ✅ python3  ($(python3 --version 2>&1))"
    else
        echo "  ❌ python3  (REQUIRED — install Python 3.10+)"
    fi
    if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1; then
        echo "  ✅ node/npm ($(node -v), npm $(npm -v))"
    else
        echo "  ❌ node/npm (REQUIRED to build Wingman Web UI — install Node.js 18+)"
    fi
    if command -v lsof >/dev/null 2>&1; then
        echo "  ✅ lsof     (port & lock management)"
    else
        echo "  ⚠️  lsof     (recommended: sudo apt install lsof / built-in on macOS)"
    fi
    if command -v cloudflared >/dev/null 2>&1; then
        echo "  ✅ cloudflared (optional: for --tunnel public HTTPS)"
    else
        echo "  ℹ️  cloudflared (optional: only needed for --tunnel mode)"
    fi
    echo ""
    echo "Usage:"
    echo "  ./wingman.sh                  Open interactive menu"
    echo "  ./wingman.sh setup            Install Python deps, build Web UI, generate SSL certs"
    echo "  ./wingman.sh start [--tunnel] Start Wingman Hub in background (HTTPS/WSS SSL default)"
    echo "  ./wingman.sh stop             Stop Wingman Hub cleanly"
    echo "  ./wingman.sh status           Show PID, HTTPS URLs, SSL certs & recent log path"
    echo "  ./wingman.sh restart          Restart Wingman Hub (HTTPS/WSS SSL default)"
    echo "  ./wingman.sh help             Show this help & tool check"
    echo "=================================================="
}

cmd_setup() {
    echo "=================================================="
    echo " 📦 CRACKER Wingman — Setup ($OS_NAME)"
    echo "=================================================="
    if ! command -v python3 >/dev/null 2>&1; then
        echo "❌ python3 not found. Please install Python 3.10+ first."
        exit 1
    fi
    if ! command -v npm >/dev/null 2>&1; then
        echo "❌ npm not found. Please install Node.js 18+ first."
        exit 1
    fi

    cd "$WINGMAN_DIR"
    if [ ! -d ".venv" ]; then
        echo "Creating Python virtual environment in wingman/.venv..."
        python3 -m venv .venv
    fi

    echo "Installing Wingman backend dependencies..."
    "$WINGMAN_DIR/.venv/bin/python3" -m pip install --upgrade pip
    "$WINGMAN_DIR/.venv/bin/python3" -m pip install -r "$WINGMAN_DIR/server/requirements.txt"

    echo "Installing & building Wingman web UI..."
    (cd "$WINGMAN_DIR/web" && npm install && npm run build)

    echo "Ensuring self-signed LAN SSL certificates..."
    (cd "$WINGMAN_DIR" && "$WINGMAN_DIR/.venv/bin/python3" -c "from server.utils.ssl import ensure_ssl_certificates; c, k = ensure_ssl_certificates(); print('SSL ready:', c)")

    echo "=================================================="
    echo " ✅ Wingman Setup Complete!"
    echo " Run ./wingman.sh start (HTTPS/WSS SSL enabled by default)"
    echo "=================================================="
}

cmd_stop() {
    local stopped=0
    if [ -f "$PID_FILE" ]; then
        local pid
        pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            echo "Stopping Wingman Hub (PID $pid)..."
            kill "$pid" 2>/dev/null || true
            for _ in $(seq 1 15); do
                if ! kill -0 "$pid" 2>/dev/null; then
                    break
                fi
                sleep 0.2
            done
            if kill -0 "$pid" 2>/dev/null; then
                kill -9 "$pid" 2>/dev/null || true
            fi
            stopped=1
        fi
        rm -f "$PID_FILE"
    fi

    if command -v lsof >/dev/null 2>&1; then
        local port_pid
        port_pid="$(lsof -ti :$PORT 2>/dev/null || true)"
        if [ -n "$port_pid" ]; then
            echo "Releasing port $PORT (PID $port_pid)..."
            kill -9 $port_pid 2>/dev/null || true
            stopped=1
        fi
        local db_pid
        db_pid="$(lsof -ti "$DATA_DIR/cracker.duckdb" 2>/dev/null || true)"
        if [ -n "$db_pid" ]; then
            echo "Releasing DuckDB lock (PID $db_pid)..."
            kill -9 $db_pid 2>/dev/null || true
            stopped=1
        fi
    fi

    if [ "$stopped" -eq 1 ]; then
        echo "✅ Wingman Hub stopped."
    else
        echo "ℹ️  Wingman Hub is not running."
    fi
}

cmd_start() {
    local enable_tunnel=0
    local extra_args=("--ssl")

    for arg in "$@"; do
        if [ "$arg" = "--tunnel" ]; then
            enable_tunnel=1
        else
            extra_args+=("$arg")
        fi
    done

    local py_bin
    py_bin="$(resolve_python)"
    if [ -z "$py_bin" ]; then
        echo "Virtual environment not found. Running setup first..."
        cmd_setup
        py_bin="$(resolve_python)"
    fi

    if [ ! -d "$WINGMAN_DIR/web/dist" ]; then
        echo "Building Wingman web frontend..."
        (cd "$WINGMAN_DIR/web" && npm run build)
    fi

    mkdir -p "$DATA_DIR"
    cmd_stop >/dev/null 2>&1 || true
    sleep 0.3

    echo "Starting Wingman Hub (HTTPS/WSS SSL default)..."
    (
        cd "$WINGMAN_DIR"
        nohup "$py_bin" -m server.main ${extra_args[@]+"${extra_args[@]}"} > "$LOG_FILE" 2>&1 &
        echo $! > "$PID_FILE"
    )

    local pid
    pid="$(cat "$PID_FILE")"
    local ready=0
    for _ in $(seq 1 40); do
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "❌ Wingman Hub exited unexpectedly. Last log lines:"
            tail -n 25 "$LOG_FILE" 2>/dev/null || true
            rm -f "$PID_FILE"
            exit 1
        fi
        if "$py_bin" -c "import socket; s=socket.socket(); rc=s.connect_ex(('127.0.0.1', $PORT)); s.close(); raise SystemExit(rc)" 2>/dev/null; then
            ready=1
            break
        fi
        sleep 0.25
    done

    if [ "$ready" -eq 0 ]; then
        echo "⚠️  Wingman Hub started (PID $pid) but port $PORT is still initializing. Check $LOG_FILE"
    else
        local lan_ip
        lan_ip="$("$py_bin" -c "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('8.8.8.8',80)); print(s.getsockname()[0]); s.close()" 2>/dev/null || echo "127.0.0.1")"
        echo "=================================================="
        echo " ✅ Wingman Hub Running (PID $pid) [SSL ON]"
        echo "    Local URL : https://127.0.0.1:$PORT"
        echo "    LAN URL   : https://$lan_ip:$PORT"
        echo "    Log File  : $LOG_FILE"
        echo "=================================================="
    fi

    if [ "$enable_tunnel" -eq 1 ]; then
        if command -v cloudflared >/dev/null 2>&1; then
            echo "Starting Cloudflare Quick Tunnel..."
            cloudflared tunnel --no-tls-verify --url "https://127.0.0.1:$PORT"
        elif command -v npx >/dev/null 2>&1; then
            echo "Starting localtunnel via npx..."
            npx -y localtunnel --port "$PORT"
        else
            echo "❌ Neither 'cloudflared' nor 'npx' was found."
            exit 1
        fi
    fi
}

cmd_status() {
    echo "=================================================="
    echo " 📊 CRACKER Wingman Hub — Status ($OS_NAME)"
    echo "=================================================="
    if is_running; then
        local pid
        pid="$(cat "$PID_FILE")"
        local py_bin
        py_bin="$(resolve_python)"
        local lan_ip="127.0.0.1"
        if [ -n "$py_bin" ]; then
            lan_ip="$("$py_bin" -c "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('8.8.8.8',80)); print(s.getsockname()[0]); s.close()" 2>/dev/null || echo "127.0.0.1")"
        fi
        echo "  State     : 🟢 RUNNING (PID $pid)"
        echo "  Protocol  : HTTPS / WSS (SSL Default)"
        echo "  Local URL : https://127.0.0.1:$PORT"
        echo "  LAN URL   : https://$lan_ip:$PORT"
        echo "  Log File  : $LOG_FILE"
    else
        echo "  State     : 🔴 STOPPED"
    fi
    if [ -f "$DATA_DIR/certs/cert.pem" ] && [ -f "$DATA_DIR/certs/key.pem" ]; then
        echo "  SSL Certs : ✅ Present ($DATA_DIR/certs/)"
    else
        echo "  SSL Certs : ⚠️  Not generated yet (auto-generated on setup/start)"
    fi
    echo "=================================================="
}

cmd_restart() {
    cmd_stop
    cmd_start "$@"
}

show_menu() {
    trap 'echo ""; cmd_stop; exit 0' INT TERM
    while true; do
        echo ""
        echo "=================================================="
        echo " 🔥 CRACKER — Wingman Hub ($OS_NAME | SSL Default)"
        echo "=================================================="
        echo "  1. Setup"
        echo "  2. Start"
        echo "  3. Stop"
        echo "  4. Status"
        echo "  5. Restart"
        echo "  6. Run in Background (keep running & exit menu)"
        echo "  0. Help (Required Tools & Usage)"
        echo "  q. Quit (stop services & exit)"
        echo "=================================================="
        printf "Select option [0-6, q]: "
        read -r choice || { cmd_stop; exit 0; }
        case "$choice" in
            1) cmd_setup ;;
            2) cmd_start ;;
            3) cmd_stop ;;
            4) cmd_status ;;
            5) cmd_restart ;;
            6)
                if ! is_running; then
                    cmd_start
                fi
                echo "✅ Wingman Hub will continue running in the background. Exiting menu."
                trap - INT TERM
                exit 0
                ;;
            0) cmd_help ;;
            q|Q)
                cmd_stop
                trap - INT TERM
                exit 0
                ;;
            *) echo "Invalid option: $choice" ;;
        esac
    done
}

if [ "$#" -eq 0 ]; then
    show_menu
else
    ACTION="$1"
    shift
    case "$ACTION" in
        1|setup)   cmd_setup "$@" ;;
        2|start)   cmd_start "$@" ;;
        3|stop)    cmd_stop "$@" ;;
        4|status)  cmd_status "$@" ;;
        5|restart) cmd_restart "$@" ;;
        0|help|-h|--help) cmd_help ;;
        *)
            echo "Unknown command: $ACTION"
            cmd_help
            exit 1
            ;;
    esac
fi
