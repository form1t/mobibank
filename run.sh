#!/bin/sh
cd "$(dirname "$0")"
PORT="${PORT:-8000}"
exec .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port "$PORT"
