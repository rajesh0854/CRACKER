#!/usr/bin/env bash
set -euo pipefail

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$DIR"

echo "=================================================="
echo " 📦 CRACKER Ubuntu Runner — Installing Dependencies"
echo "=================================================="

SYS_PYTHON="/usr/bin/python3"
if [ ! -x "$SYS_PYTHON" ]; then
    SYS_PYTHON="$(command -v python3)"
fi

if ! "$SYS_PYTHON" -c "import gi; gi.require_version('Gtk', '3.0')" 2>/dev/null; then
    echo "❌ System GTK3 (python3-gi) not found. Install it with:"
    echo "   sudo apt update && sudo apt install -y python3-gi python3-gi-cairo gir1.2-gtk-3.0"
    exit 1
fi

# Always recreate/create .venv with --system-site-packages from system Python so GTK3/gi is inherited
if [ ! -d ".venv" ] || ! "$DIR/.venv/bin/python3" -c "import gi" 2>/dev/null; then
    rm -rf .venv
    echo "Creating Python virtual environment (.venv with --system-site-packages)..."
    "$SYS_PYTHON" -m venv --system-site-packages .venv
fi

"$DIR/.venv/bin/python3" -m pip install --upgrade pip
"$DIR/.venv/bin/python3" -m pip install -r "$DIR/requirements.txt"

echo "=================================================="
echo " ✅ Ubuntu Runner Ready!"
echo " Run ./start.sh to launch Stealth Overlay + Screen Agent together."
echo " Optional: ./start.sh --overlay-only  or  ./start.sh --screen-only"
echo " Tip: Install 'ffmpeg' + 'xclip' for hardware-grade H.264 & clipboard sync:"
echo "      sudo apt install -y ffmpeg xclip"
echo "=================================================="
