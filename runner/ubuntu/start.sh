#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# CRACKER Unified Ubuntu Stealth Runner Launcher
# Launches BOTH Stealth Overlay + Stealth Screen Sharing Agent in one command.
#
# Mode flags (optional):
#   (default)       Launch Stealth Overlay + Stealth Screen Agent together
#   --overlay-only  Launch only the Stealth Overlay (alias: --no-screen)
#   --screen-only   Launch only the headless Stealth Screen Agent
#
# Shared flags:    --host <ip:port>  --session <CODE>  --ssl  --quiet  --no-cache
# Overlay flags:   --opacity <0.2-1> --mic --audio <both|sys|mic> --auto-ghost
# Screen flags:    --view-only --no-local-priority --standalone
# ==============================================================================

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
ROOT_DIR="$( cd "$DIR/../.." && pwd )"

MODE="both"
HAS_EXPLICIT_SESSION=0
IS_HEADLESS_TEST=0

OVERLAY_ARGS=()
SCREEN_ARGS=()

while [ "$#" -gt 0 ]; do
    case "$1" in
        --overlay-only|--no-screen)
            MODE="overlay"
            shift
            ;;
        --screen-only)
            MODE="screen"
            shift
            ;;
        --host)
            OVERLAY_ARGS+=("$1" "${2:-}")
            SCREEN_ARGS+=("$1" "${2:-}")
            shift 2
            ;;
        --session)
            HAS_EXPLICIT_SESSION=1
            OVERLAY_ARGS+=("$1" "${2:-}")
            SCREEN_ARGS+=("$1" "${2:-}")
            shift 2
            ;;
        --ssl|--quiet|--no-cache)
            OVERLAY_ARGS+=("$1")
            SCREEN_ARGS+=("$1")
            shift
            ;;
        --view-only|--no-local-priority|--standalone)
            SCREEN_ARGS+=("$1")
            shift
            ;;
        --opacity|--audio|--timeout)
            OVERLAY_ARGS+=("$1" "${2:-}")
            if [ "$1" = "--timeout" ]; then
                SCREEN_ARGS+=("$1" "${2:-}")
            fi
            shift 2
            ;;
        --headless-test)
            IS_HEADLESS_TEST=1
            OVERLAY_ARGS+=("$1")
            SCREEN_ARGS+=("$1")
            shift
            ;;
        *)
            OVERLAY_ARGS+=("$1")
            shift
            ;;
    esac
done

# For --headless-test without --screen-only, run overlay headless smoke test directly
if [ "$IS_HEADLESS_TEST" -eq 1 ] && [ "$MODE" = "both" ]; then
    MODE="overlay"
fi

SYS_PYTHON="/usr/bin/python3"
if [ ! -x "$SYS_PYTHON" ]; then
    SYS_PYTHON="$(command -v python3)"
fi

# Resolve Python interpreter for Overlay (requires gi + websockets + zeroconf)
resolve_python() {
    if [ -x "$DIR/.venv/bin/python3" ] && "$DIR/.venv/bin/python3" -c "import gi, websockets, zeroconf" 2>/dev/null; then
        PYTHON_BIN="$DIR/.venv/bin/python3"
    elif [ -d "$ROOT_DIR/.venv" ] && "$SYS_PYTHON" -c "import gi" 2>/dev/null; then
        PYTHON_BIN="$SYS_PYTHON"
        SITE_DIR="$(ls -d "$ROOT_DIR"/.venv/lib/python*/site-packages 2>/dev/null | head -n 1 || true)"
        if [ -n "$SITE_DIR" ]; then
            export PYTHONPATH="${SITE_DIR}${PYTHONPATH:+:$PYTHONPATH}"
        fi
    else
        "$DIR/install.sh"
        PYTHON_BIN="$DIR/.venv/bin/python3"
    fi
}

resolve_python

# Resolve Screen Agent Python (needs websockets + zeroconf + PIL + mss; falls back cleanly if mss not yet in root venv)
SCREEN_PYTHON="$PYTHON_BIN"
if [ "$MODE" != "overlay" ]; then
    if ! "$SCREEN_PYTHON" -c "import websockets, zeroconf, PIL, mss" 2>/dev/null; then
        if [ -x "$DIR/.venv/bin/python3" ] && "$DIR/.venv/bin/python3" -c "import websockets, zeroconf, PIL, mss" 2>/dev/null; then
            SCREEN_PYTHON="$DIR/.venv/bin/python3"
        elif [ -x "$ROOT_DIR/.venv/bin/python3" ] && "$ROOT_DIR/.venv/bin/python3" -c "import websockets, zeroconf, PIL, mss" 2>/dev/null; then
            SCREEN_PYTHON="$ROOT_DIR/.venv/bin/python3"
        elif [ "$IS_HEADLESS_TEST" -eq 0 ]; then
            "$DIR/install.sh"
            PYTHON_BIN="$DIR/.venv/bin/python3"
            SCREEN_PYTHON="$DIR/.venv/bin/python3"
        fi
    fi
fi

# On GNOME Wayland, XWayland (GDK_BACKEND=x11) enables reliable always-on-top, skip-taskbar, and Ghost click-through
if [ -n "${DISPLAY:-}" ]; then
    export GDK_BACKEND="${GDK_BACKEND:-x11}"
fi

if [ "$MODE" = "overlay" ]; then
    echo "Launching CRACKER Ubuntu Stealth Overlay..."
    exec "$PYTHON_BIN" "$DIR/overlay.py" "${OVERLAY_ARGS[@]}"
fi

if [ "$MODE" = "screen" ]; then
    echo "Launching CRACKER Ubuntu Stealth Screen Agent..."
    exec "$SCREEN_PYTHON" "$DIR/screen_agent.py" "${SCREEN_ARGS[@]}"
fi

# MODE == "both": Launch Stealth Overlay + Stealth Screen Agent under a single managed lifecycle
OVERLAY_PID=""
SCREEN_PID=""

cleanup() {
    local code=$?
    trap - EXIT INT TERM
    if [ -n "$SCREEN_PID" ] && kill -0 "$SCREEN_PID" 2>/dev/null; then
        kill "$SCREEN_PID" 2>/dev/null || true
    fi
    if [ -n "$OVERLAY_PID" ] && kill -0 "$OVERLAY_PID" 2>/dev/null; then
        kill "$OVERLAY_PID" 2>/dev/null || true
    fi
    wait 2>/dev/null || true
    exit "$code"
}
trap cleanup EXIT INT TERM

echo "Launching CRACKER Ubuntu Stealth Runner (Overlay + Screen Agent)..."
"$PYTHON_BIN" "$DIR/overlay.py" "${OVERLAY_ARGS[@]}" &
OVERLAY_PID=$!

# Wait briefly for Overlay to register & write runtime session file so Screen Agent attaches to the exact same 4-digit code
if [ "$HAS_EXPLICIT_SESSION" -eq 0 ]; then
    SESSION_FILE="/tmp/.sys-ui-$(id -u)/session.json"
    for _ in $(seq 1 40); do
        if ! kill -0 "$OVERLAY_PID" 2>/dev/null; then
            wait "$OVERLAY_PID"
            exit $?
        fi
        if [ -f "$SESSION_FILE" ] && grep -q "\"pid\": $OVERLAY_PID" "$SESSION_FILE" 2>/dev/null; then
            break
        fi
        sleep 0.2
    done
fi

if kill -0 "$OVERLAY_PID" 2>/dev/null; then
    "$SCREEN_PYTHON" "$DIR/screen_agent.py" --parent-pid "$OVERLAY_PID" "${SCREEN_ARGS[@]}" &
    SCREEN_PID=$!
fi

wait "$OVERLAY_PID"
