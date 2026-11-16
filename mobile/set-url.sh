#!/usr/bin/env bash
# Point the apps at your live site, then re-sync:  ./set-url.sh https://your-domain.com
set -e
cd "$(dirname "$0")"
[ -n "$1" ] || { echo "usage: ./set-url.sh https://your-domain.com"; exit 1; }
case "$1" in https://*) CLEAR=false;; *) CLEAR=true;; esac
python3 - "$1" "$CLEAR" <<'PY'
import json, sys
c = json.load(open("capacitor.config.json"))
c["server"]["url"] = sys.argv[1].rstrip("/"); c["server"]["cleartext"] = sys.argv[2] == "true"
json.dump(c, open("capacitor.config.json", "w"), indent=2)
PY
npx cap sync
echo "Apps now load $1"
