#!/usr/bin/env bash
set -euo pipefail

# Unified lightweight CLI controller for Ubuntu Stealth Runner (Overlay + Screen Agent)
# Ideal for GNOME Keyboard Shortcuts.
#
# Overlay commands: toggle-hide | toggle-ghost | toggle-header | toggle-audio | scroll-up | scroll-down | clear | signal 1..5
# Screen commands:  screen-pause | screen-resume | revoke-control | screen-status
# Both:             quit

if [ "$#" -lt 1 ]; then
    echo "Usage: $0 <toggle-hide|toggle-ghost|toggle-header|toggle-audio|scroll-up|scroll-down|clear|signal 1..5|screen-pause|screen-resume|revoke-control|screen-status|quit>"
    exit 1
fi

OVERLAY_SOCK="/tmp/cracker-runner-$(id -u).sock"
SCREEN_SOCK="/tmp/cracker-screen-$(id -u).sock"
CMD="$*"

python3 - "$OVERLAY_SOCK" "$SCREEN_SOCK" "$CMD" <<'PY'
import socket, sys

overlay_sock, screen_sock, cmd = sys.argv[1], sys.argv[2], sys.argv[3].strip()
lower = cmd.lower()

def send_sock(path: str, payload: str):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(1.5)
        s.connect(path)
        s.sendall((payload + "\n").encode("utf-8"))
        resp = s.recv(1024).decode("utf-8", errors="ignore").strip()
        s.close()
        return resp
    except Exception:
        return None

screen_map = {
    "screen-pause": "pause",
    "pause": "pause",
    "stop-share": "pause",
    "screen-resume": "resume",
    "resume": "resume",
    "revoke-control": "revoke-control",
    "revoke": "revoke-control",
    "screen-status": "status",
}

if lower == "quit":
    r1 = send_sock(screen_sock, "quit")
    r2 = send_sock(overlay_sock, "quit")
    sys.exit(0 if (r1 == "OK" or r2 == "OK") else 1)

if lower in screen_map:
    mapped = screen_map[lower]
    resp = send_sock(screen_sock, mapped)
    if mapped == "status":
        if resp is None:
            sys.exit(1)
        print(resp)
        sys.exit(0)
    sys.exit(0 if resp == "OK" else 1)

resp = send_sock(overlay_sock, cmd)
sys.exit(0 if resp == "OK" else 1)
PY
