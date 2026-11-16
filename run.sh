#!/usr/bin/env bash
# Starts the Musego site and the uptime watchdog (emails ALERT_EMAIL if the site is down 5+ minutes).
# Optional config: copy .env.example to .env and fill it in.
cd "$(dirname "$0")"
[ -f .env ] && set -a && . ./.env && set +a
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r server/requirements.txt
cd server
PORT="${PORT:-8000}"
SITE_URL="http://127.0.0.1:$PORT" ../.venv/bin/python watchdog.py &
WD=$!
trap 'kill $WD 2>/dev/null' EXIT
../.venv/bin/uvicorn app:app --host 0.0.0.0 --port "$PORT"
