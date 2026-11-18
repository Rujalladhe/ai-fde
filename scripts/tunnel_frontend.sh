#!/usr/bin/env bash
# Public HTTPS link to the app, so a specialist's PHONE can open the On-call page.
# Everything through it (except Agora's /llm) needs the team key, which this script creates once.
set -euo pipefail
cd "$(dirname "$0")/.."
if ! grep -q '^TEAM_KEY=.\+' .env; then
  KEY=$(openssl rand -hex 16)
  if grep -q '^TEAM_KEY=' .env; then sed -i '' -E "s#^TEAM_KEY=.*#TEAM_KEY=$KEY#" .env; else echo "TEAM_KEY=$KEY" >> .env; fi
  echo "Created TEAM_KEY in .env"
fi
LOG=$(mktemp -t tunnelfe)
cloudflared tunnel --no-autoupdate --url http://localhost:5173 >"$LOG" 2>&1 &
PID=$!
for _ in $(seq 1 30); do
  URL=$(grep -Eo 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOG" | head -1 || true)
  [ -n "$URL" ] && break
  sleep 1
done
if [ -z "${URL:-}" ]; then echo "Tunnel did not start; log: $LOG"; kill $PID; exit 1; fi
if grep -q '^FRONTEND_PUBLIC_URL=' .env; then sed -i '' -E "s#^FRONTEND_PUBLIC_URL=.*#FRONTEND_PUBLIC_URL=$URL#" .env; else echo "FRONTEND_PUBLIC_URL=$URL" >> .env; fi
echo "App public link: $URL (pid $PID). Restart the backend, then get the On-call link from /api/oncall/link."
wait $PID
