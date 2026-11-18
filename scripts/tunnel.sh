#!/usr/bin/env bash
# Start a Cloudflare quick tunnel to the backend and write its URL into .env as PUBLIC_BASE_URL.
# Agora's cloud calls our LLM endpoint through this URL. Restart the backend afterwards.
set -euo pipefail
cd "$(dirname "$0")/.."
LOG=$(mktemp -t tunnel)
cloudflared tunnel --no-autoupdate --url http://localhost:8000 >"$LOG" 2>&1 &
PID=$!
for _ in $(seq 1 30); do
  URL=$(grep -Eo 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOG" | head -1 || true)
  [ -n "$URL" ] && break
  sleep 1
done
if [ -z "${URL:-}" ]; then echo "Tunnel did not start; log: $LOG"; kill $PID; exit 1; fi
if grep -q '^PUBLIC_BASE_URL=' .env; then
  sed -i '' -E "s#^PUBLIC_BASE_URL=.*#PUBLIC_BASE_URL=$URL#" .env
else
  echo "PUBLIC_BASE_URL=$URL" >> .env
fi
echo "Tunnel: $URL (pid $PID). Written to .env. Keep this running."
wait $PID
