#!/bin/sh
# Starts the suite on Linux or macOS. The first start creates .venv and installs the packages.
set -e
cd "$(dirname "$0")"
PY=.venv/bin/python

if [ ! -x "$PY" ]; then
    for name in python3.12 python3.13 python3.14 python3; do
        if command -v "$name" >/dev/null 2>&1 && "$name" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
            echo "Setting up for the first time. This needs the internet once and takes a few minutes."
            "$name" -m venv .venv
            break
        fi
    done
fi
if [ ! -x "$PY" ]; then
    echo "Python 3.12 or newer was not found. Install it, then run this file again."
    exit 1
fi

if ! cmp -s requirements.txt .venv/installed.txt; then
    echo "Installing the packages."
    # An interrupted first start can leave .venv without pip.
    "$PY" -m pip --version >/dev/null 2>&1 || "$PY" -m ensurepip >/dev/null
    "$PY" -m pip install --disable-pip-version-check --prefer-binary -r requirements.txt
    cp requirements.txt .venv/installed.txt
fi
exec "$PY" run.py "$@"
