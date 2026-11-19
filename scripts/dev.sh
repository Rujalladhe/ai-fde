#!/usr/bin/env bash
# One command for the whole stack: MongoDB (Docker), tunnel, backend, frontend. Ctrl+C stops all.
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose up -d
[ "$(uname)" = "Darwin" ] && [ ! -x backend/bin/macocr ] && ./scripts/build_macocr.sh || true   # fast, exact OCR on macOS
trap 'kill 0' EXIT
./scripts/tunnel.sh &
for _ in $(seq 1 40); do grep -q '^PUBLIC_BASE_URL=https' .env && break; sleep 1; done
(cd backend && .venv/bin/uvicorn app.main:app --port 8000) &
(cd frontend && npx vite --port 5173) &
echo "Open http://localhost:5173"
wait
