#!/usr/bin/env bash
# Starts the app. The first run makes a private Python environment in .venv.
set -e
cd "$(dirname "$(readlink -f "$0")")"
if [ ! -e .venv/ready ]; then
    echo "First run: installing the app's libraries into $PWD/.venv"
    /usr/bin/python3 -m venv .venv || { echo "Run: sudo apt install python3-venv   then try again."; exit 1; }
    .venv/bin/pip install --quiet --upgrade pip
    .venv/bin/pip install --quiet -r requirements.txt
    touch .venv/ready
fi
if ! ldconfig -p | grep -q libxcb-cursor; then
    echo "If the window does not open, run: sudo apt install libxcb-cursor0"
fi
exec .venv/bin/python -m meterview "$@"
