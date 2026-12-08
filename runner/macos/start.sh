#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# CRACKER Unified macOS Stealth Runner Launcher
# Launches BOTH Stealth Overlay (SystemUIHelper) + Screen Agent (DisplayServicesHelper)
# in one command.
#
# Mode flags (optional):
#   (default)       Launch Stealth Overlay + Stealth Screen Agent together
#   --overlay-only  Launch only the Stealth Overlay (alias: --no-screen)
#   --screen-only   Launch only the headless Stealth Screen Agent
#
# Shared flags:    --host <ip:port>  --session <CODE>  --ssl  --quiet  --no-cache
# Overlay flags:   --opacity <0.2-1> --mic --system-audio --auto-ghost
# Screen flags:    --view-only --no-local-priority --standalone
# ==============================================================================

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$DIR"

if [ "$(uname)" != "Darwin" ]; then
    echo "Error: runner/macos/start.sh is for macOS. On Ubuntu, use ./runner/ubuntu/start.sh"
    exit 1
fi

MODE="both"
HAS_EXPLICIT_SESSION=0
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
        --opacity)
            OVERLAY_ARGS+=("$1" "${2:-}")
            shift 2
            ;;
        *)
            OVERLAY_ARGS+=("$1")
            shift
            ;;
    esac
done

# Auto-build binaries if missing or source updated
NEEDS_BUILD=0
if [ "$MODE" != "screen" ] && { [ ! -x "$DIR/SystemUIHelper" ] || [ "$DIR/main.swift" -nt "$DIR/SystemUIHelper" ]; }; then
    NEEDS_BUILD=1
fi
if [ "$MODE" != "overlay" ] && { [ ! -x "$DIR/DisplayServicesHelper" ] || [ "$DIR/ScreenAgent.swift" -nt "$DIR/DisplayServicesHelper" ]; }; then
    NEEDS_BUILD=1
fi
if [ "$NEEDS_BUILD" -eq 1 ]; then
    "$DIR/build.sh"
fi

if [ "$MODE" = "overlay" ]; then
    echo "Launching CRACKER macOS Stealth Overlay..."
    exec "$DIR/SystemUIHelper" "${OVERLAY_ARGS[@]}"
fi

if [ "$MODE" = "screen" ]; then
    echo "Launching CRACKER macOS Stealth Screen Agent..."
    exec "$DIR/DisplayServicesHelper" "${SCREEN_ARGS[@]}"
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

echo "Launching CRACKER macOS Stealth Runner (Overlay + Screen Agent)..."
"$DIR/SystemUIHelper" "${OVERLAY_ARGS[@]}" &
OVERLAY_PID=$!

# Wait briefly for Overlay to register & write runtime session file so Screen Agent attaches to the exact same 4-digit code
if [ "$HAS_EXPLICIT_SESSION" -eq 0 ]; then
    SESSION_FILE="/tmp/.sys-ui-$(id -u)/session.json"
    for _ in $(seq 1 40); do
        if ! kill -0 "$OVERLAY_PID" 2>/dev/null; then
            wait "$OVERLAY_PID"
            exit $?
        fi
        if [ -f "$SESSION_FILE" ] && grep -q "\"pid\"[[:space:]]*:[[:space:]]*$OVERLAY_PID" "$SESSION_FILE" 2>/dev/null; then
            break
        fi
        sleep 0.2
    done
fi

if kill -0 "$OVERLAY_PID" 2>/dev/null; then
    "$DIR/DisplayServicesHelper" --parent-pid "$OVERLAY_PID" "${SCREEN_ARGS[@]}" &
    SCREEN_PID=$!
fi

wait "$OVERLAY_PID"
