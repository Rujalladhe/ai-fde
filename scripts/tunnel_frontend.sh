#!/usr/bin/env bash
# Public HTTPS link to the app, so a specialist's PHONE can open the On-call page.
# Everything through it (except Agora's /llm) needs the team key, which this script creates once.
# Keep this running: when the Mac's network drops long enough for Cloudflare to delete the address, it starts a new
# tunnel and writes the new link (scripts/tunnel_keep.sh); the backend picks it up by itself, phones need the new link.
set -euo pipefail
cd "$(dirname "$0")/.."
if ! grep -q '^TEAM_KEY=.\+' .env; then
  KEY=$(openssl rand -hex 16)
  if grep -q '^TEAM_KEY=' .env; then sed -i '' -E "s#^TEAM_KEY=.*#TEAM_KEY=$KEY#" .env; else echo "TEAM_KEY=$KEY" >> .env; fi
  echo "Created TEAM_KEY in .env"
fi
PORT=5173 KEY=FRONTEND_PUBLIC_URL NAME=tunnelfe PING=/
. scripts/tunnel_keep.sh
start || exit 1
write_env
echo "App public link: $URL (pid $PID). Get the On-call link from /api/oncall/link."
keep
