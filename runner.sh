#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# CRACKER — Unified Stealth Runner Manager (Ubuntu & macOS)
# Interactive Menu: ./runner.sh
# Direct CLI:       ./runner.sh [setup|start|stop|status|restart|help] [--host <ip:port>]
# SSL (HTTPS/WSS) is enabled by default.
# ==============================================================================

ROOT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
OS_NAME="$(uname -s)"
RUNTIME_DIR="/tmp/.sys-ui-$(id -u)"
OVERLAY_PID_FILE="$RUNTIME_DIR/overlay.pid"
SCREEN_PID_FILE="$RUNTIME_DIR/screen.pid"
OVERLAY_LOG="$RUNTIME_DIR/overlay.log"
SCREEN_LOG="$RUNTIME_DIR/screen.log"

mkdir -p "$RUNTIME_DIR"
chmod 700 "$RUNTIME_DIR" 2>/dev/null || true

pid_alive() {
    local f="$1"
    if [ -f "$f" ]; then
        local p
        p="$(cat "$f" 2>/dev/null || true)"
        if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then
            return 0
        fi
    fi
    return 1
}

cmd_help() {
    echo "=================================================="
    echo " 📘 CRACKER Stealth Runner — Help & Requirements"
    echo "=================================================="
    echo "Detected OS: $OS_NAME"
    echo ""
    echo "Required Tools:"
    if [ "$OS_NAME" = "Darwin" ]; then
        if command -v swiftc >/dev/null 2>&1; then
            echo "  ✅ swiftc   ($(swiftc --version 2>&1 | head -n 1))"
        else
            echo "  ❌ swiftc   (REQUIRED — install Xcode Command Line Tools: xcode-select --install)"
        fi
        echo "  ℹ️  macOS Permissions Required (System Settings -> Privacy & Security):"
        echo "     • Screen Recording (for DisplayServicesHelper / Terminal)"
        echo "     • Accessibility    (for remote mouse & keyboard control)"
    else
        if command -v python3 >/dev/null 2>&1; then
            echo "  ✅ python3  ($(python3 --version 2>&1))"
        else
            echo "  ❌ python3  (REQUIRED — sudo apt install python3 python3-venv)"
        fi
        if python3 -c "import gi; gi.require_version('Gtk', '3.0')" 2>/dev/null; then
            echo "  ✅ GTK3/gi  (python3-gi + gir1.2-gtk-3.0)"
        else
            echo "  ❌ GTK3/gi  (REQUIRED — sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0)"
        fi
        if python3 -c "import gi; gi.require_version('Gst', '1.0'); from gi.repository import Gst; Gst.init(None); assert Gst.ElementFactory.make('pipewiresrc') is not None" 2>/dev/null; then
            echo "  ✅ PipeWire (GStreamer pipewiresrc — native Wayland screen capture ready)"
        else
            echo "  ⚠️  PipeWire (for Wayland screen share: sudo apt install gstreamer1.0-pipewire gir1.2-gstreamer-1.0)"
        fi
        if command -v xclip >/dev/null 2>&1 || command -v wl-copy >/dev/null 2>&1; then
            echo "  ✅ Clipboard (xclip/wl-copy)"
        else
            echo "  ℹ️  Clipboard (optional: sudo apt install xclip wl-clipboard)"
        fi
    fi
    echo ""
    echo "Usage:"
    echo "  ./runner.sh                          Open interactive menu"
    echo "  ./runner.sh setup                    Install dependencies / compile native binaries"
    echo "  ./runner.sh start [--host ip:port]   Start Overlay + Screen Agent (SSL default)"
    echo "  ./runner.sh stop                     Stop Overlay & Screen Agent cleanly"
    echo "  ./runner.sh status                   Show running PIDs, OS & log paths"
    echo "  ./runner.sh restart [--host ip:port] Restart Runner cleanly (SSL default)"
    echo "  ./runner.sh help                     Show this help & tool check"
    echo "=================================================="
}

cmd_setup() {
    echo "=================================================="
    echo " 📦 CRACKER Runner — Setup ($OS_NAME)"
    echo "=================================================="
    if [ "$OS_NAME" = "Darwin" ]; then
        if ! command -v swiftc >/dev/null 2>&1; then
            echo "❌ swiftc not found. Run: xcode-select --install"
            exit 1
        fi
        local mac_dir="$ROOT_DIR/runner/macos"
        cd "$mac_dir"
        echo "Building macOS Stealth Overlay (SystemUIHelper)..."
        swiftc -module-cache-path /tmp/swift-cache -O -o SystemUIHelper main.swift \
            -framework Cocoa -framework AVFoundation -framework Carbon -framework CoreMedia -framework ScreenCaptureKit
        chmod +x SystemUIHelper
        echo "Building macOS Stealth Screen Agent (DisplayServicesHelper)..."
        swiftc -module-cache-path /tmp/swift-cache -O -o DisplayServicesHelper ScreenAgent.swift \
            -framework Cocoa -framework CoreGraphics -framework CoreMedia -framework CoreVideo \
            -framework VideoToolbox -framework Carbon -framework ImageIO -framework UniformTypeIdentifiers -framework ScreenCaptureKit
        chmod +x DisplayServicesHelper
        echo "✅ macOS Runner binaries built."
    else
        local ub_dir="$ROOT_DIR/runner/ubuntu"
        local sys_py="/usr/bin/python3"
        [ -x "$sys_py" ] || sys_py="$(command -v python3)"
        if ! "$sys_py" -c "import gi; gi.require_version('Gtk', '3.0')" 2>/dev/null; then
            echo "❌ System GTK3 (python3-gi) not found. Install with:"
            echo "   sudo apt update && sudo apt install -y python3-gi python3-gi-cairo gir1.2-gtk-3.0"
            exit 1
        fi
        cd "$ub_dir"
        if [ ! -d ".venv" ] || ! "$ub_dir/.venv/bin/python3" -c "import gi" 2>/dev/null; then
            rm -rf .venv
            echo "Creating Python virtual environment (with --system-site-packages)..."
            "$sys_py" -m venv --system-site-packages .venv
        fi
        "$ub_dir/.venv/bin/python3" -m pip install --upgrade pip
        "$ub_dir/.venv/bin/python3" -m pip install -r "$ub_dir/requirements.txt"
        echo "✅ Ubuntu Runner dependencies installed."
    fi
}

cmd_stop() {
    local stopped=0
    for f in "$SCREEN_PID_FILE" "$OVERLAY_PID_FILE"; do
        if [ -f "$f" ]; then
            local p
            p="$(cat "$f" 2>/dev/null || true)"
            if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then
                kill "$p" 2>/dev/null || true
                sleep 0.2
                if kill -0 "$p" 2>/dev/null; then
                    kill -9 "$p" 2>/dev/null || true
                fi
                stopped=1
            fi
            rm -f "$f"
        fi
    done
    rm -f "$RUNTIME_DIR/session.json"
    # Also clean up any orphaned legacy runner processes without PID files
    if [ "$OS_NAME" = "Darwin" ]; then
        pkill -f "runner/macos/SystemUIHelper" 2>/dev/null && stopped=1 || true
        pkill -f "runner/macos/DisplayServicesHelper" 2>/dev/null && stopped=1 || true
    else
        pkill -f "runner/ubuntu/overlay.py" 2>/dev/null && stopped=1 || true
        pkill -f "runner/ubuntu/screen_agent.py" 2>/dev/null && stopped=1 || true
    fi
    if [ "$stopped" -eq 1 ]; then
        echo "✅ Runner stopped."
    else
        echo "ℹ️  Runner is not running."
    fi
}

cmd_start() {
    local mode="both"
    local overlay_args=("--ssl")
    local screen_args=("--ssl")

    while [ "$#" -gt 0 ]; do
        case "$1" in
            --overlay-only|--no-screen) mode="overlay"; shift ;;
            --screen-only) mode="screen"; shift ;;
            --host)
                overlay_args+=("$1" "${2:-}")
                screen_args+=("$1" "${2:-}")
                shift 2
                ;;
            --no-ssl|--quiet|--no-cache)
                overlay_args+=("$1")
                screen_args+=("$1")
                shift
                ;;
            --view-only|--no-local-priority)
                screen_args+=("$1")
                shift
                ;;
            *)
                overlay_args+=("$1")
                shift
                ;;
        esac
    done

    cmd_stop >/dev/null 2>&1 || true

    if [ "$OS_NAME" = "Darwin" ]; then
        local mac_dir="$ROOT_DIR/runner/macos"
        if [ ! -x "$mac_dir/SystemUIHelper" ] || [ "$mac_dir/main.swift" -nt "$mac_dir/SystemUIHelper" ] || \
           [ ! -x "$mac_dir/DisplayServicesHelper" ] || [ "$mac_dir/ScreenAgent.swift" -nt "$mac_dir/DisplayServicesHelper" ]; then
            cmd_setup
        fi
        if [ "$mode" != "screen" ]; then
            nohup "$mac_dir/SystemUIHelper" ${overlay_args[@]+"${overlay_args[@]}"} > "$OVERLAY_LOG" 2>&1 &
            echo $! > "$OVERLAY_PID_FILE"
        fi
        if [ "$mode" != "overlay" ]; then
            nohup "$mac_dir/DisplayServicesHelper" ${screen_args[@]+"${screen_args[@]}"} > "$SCREEN_LOG" 2>&1 &
            echo $! > "$SCREEN_PID_FILE"
        fi
    else
        local ub_dir="$ROOT_DIR/runner/ubuntu"
        local py_bin="$ub_dir/.venv/bin/python3"
        if [ ! -x "$py_bin" ] || ! "$py_bin" -c "import gi, websockets, zeroconf, PIL, mss" 2>/dev/null; then
            cmd_setup
        fi
        if [ -n "${DISPLAY:-}" ]; then
            export GDK_BACKEND="${GDK_BACKEND:-x11}"
        fi
        if [ "$mode" != "screen" ]; then
            nohup "$py_bin" "$ub_dir/overlay.py" ${overlay_args[@]+"${overlay_args[@]}"} > "$OVERLAY_LOG" 2>&1 &
            echo $! > "$OVERLAY_PID_FILE"
        fi
        if [ "$mode" != "overlay" ]; then
            nohup "$py_bin" "$ub_dir/screen_agent.py" ${screen_args[@]+"${screen_args[@]}"} > "$SCREEN_LOG" 2>&1 &
            echo $! > "$SCREEN_PID_FILE"
        fi
    fi

    sleep 0.5
    echo "=================================================="
    echo " ✅ CRACKER Runner Started ($OS_NAME | SSL Default)"
    if pid_alive "$OVERLAY_PID_FILE"; then
        echo "    Overlay PID : $(cat "$OVERLAY_PID_FILE") (Log: $OVERLAY_LOG)"
    fi
    if pid_alive "$SCREEN_PID_FILE"; then
        echo "    Screen PID  : $(cat "$SCREEN_PID_FILE") (Log: $SCREEN_LOG)"
    fi
    echo "    Open Wingman Hub in browser and click this Runner to connect."
    echo "=================================================="
}

cmd_status() {
    echo "=================================================="
    echo " 📊 CRACKER Stealth Runner — Status ($OS_NAME)"
    echo "=================================================="
    if pid_alive "$OVERLAY_PID_FILE"; then
        echo "  Overlay      : 🟢 RUNNING (PID $(cat "$OVERLAY_PID_FILE"))"
    else
        echo "  Overlay      : 🔴 STOPPED"
    fi
    if pid_alive "$SCREEN_PID_FILE"; then
        echo "  Screen Agent : 🟢 RUNNING (PID $(cat "$SCREEN_PID_FILE"))"
    else
        echo "  Screen Agent : 🔴 STOPPED"
    fi
    echo "  Protocol     : HTTPS / WSS (SSL Default)"
    echo "  Logs         : $OVERLAY_LOG | $SCREEN_LOG"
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
        echo " 🖥️  CRACKER — Stealth Runner ($OS_NAME | SSL Default)"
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
            2)
                printf "Wingman Hub IP:port (press Enter for WiFi auto-discover): "
                read -r custom_host || custom_host=""
                if [ -n "$custom_host" ]; then
                    cmd_start --host "$custom_host"
                else
                    cmd_start
                fi
                ;;
            3) cmd_stop ;;
            4) cmd_status ;;
            5) cmd_restart ;;
            6)
                if ! pid_alive "$OVERLAY_PID_FILE" && ! pid_alive "$SCREEN_PID_FILE"; then
                    cmd_start
                fi
                echo "✅ Runner will continue running in the background. Exiting menu."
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
