#!/bin/sh
# Start the PakkaBid web app on http://127.0.0.1:8765
cd "$(dirname "$0")/.." && exec .venv/bin/python app/server.py "${1:-8765}"
