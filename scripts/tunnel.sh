#!/usr/bin/env bash
# Start a Cloudflare quick tunnel to the backend and write its URL into .env as PUBLIC_BASE_URL.
# Agora's cloud calls our LLM endpoint through this URL. Keep this running: when the Mac's network drops long enough
# for Cloudflare to delete the address, it starts a new tunnel and writes the new URL (scripts/tunnel_keep.sh); the
# backend picks it up by itself.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT=8000 KEY=PUBLIC_BASE_URL NAME=tunnel PING=/llm/ping
. scripts/tunnel_keep.sh
start || exit 1
write_env
echo "Tunnel: $URL (pid $PID). Written to .env. Keep this running."
keep
