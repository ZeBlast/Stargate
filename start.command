#!/bin/sh
# Stargate: the same app on every computer. The first time, it asks whether
# this computer is the hub. (Mac: double-click this file. Linux: ./start.sh)
#   ./start.sh            starts Stargate in the background and opens it in your browser
#   ./start.sh --console  runs the hub in this terminal instead
cd "$(dirname "$0")"
PY=python3
if ! $PY -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  echo "Stargate needs Python 3.11 or newer (python3 --version shows yours)."
  exit 1
fi
# Helper packages go in a private folder (.venv) next to the app, checked
# against the hashes in requirements.txt.
if [ ! -f .secrets/deps-v6-ok ]; then
  echo "Installing helper packages, one time..."
  $PY -m venv .venv && .venv/bin/python -m pip install -q --require-hashes -r requirements.txt \
    && mkdir -p .secrets && touch .secrets/deps-v6-ok || { echo "Installing the helper packages failed. On Debian or Ubuntu, first run: sudo apt install python3-venv"; exit 1; }
fi
[ -x .venv/bin/python ] && PY=.venv/bin/python
if [ "$1" = "--console" ]; then
  shift
  exec $PY stargate.py "$@"
fi
exec $PY stargate_app.py "$@"
