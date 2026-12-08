#!/usr/bin/env bash
set -euo pipefail

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$DIR"

echo "=================================================="
echo " 📦 CRACKER Wingman — Installing Dependencies"
echo "=================================================="

if [ ! -d ".venv" ]; then
    echo "Creating Python virtual environment in wingman/.venv..."
    python3 -m venv .venv
fi

source .venv/bin/activate
echo "Installing Wingman backend dependencies..."
pip install --upgrade pip
pip install -r server/requirements.txt

echo "Installing & building Wingman web UI..."
cd web
npm install
npm run build
cd ..

echo "=================================================="
echo " ✅ Wingman Installation Complete!"
echo " Run ./wingman/start.sh to launch Wingman Hub."
echo "=================================================="
