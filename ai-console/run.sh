#!/bin/sh
# Start the console on http://localhost:8080 (needs the can-fd-workstation container running).
cd "$(dirname "$0")" && exec .venv/bin/python app.py
