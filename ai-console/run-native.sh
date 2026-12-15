#!/bin/sh
# Native window (no browser). The CAN container keeps running on its own; this only opens the UI.
cd "$(dirname "$0")" && exec .venv/bin/python native.py "$@"
