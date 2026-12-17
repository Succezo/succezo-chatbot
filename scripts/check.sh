#!/bin/bash
# Local server check (per app_creation_local_server_checks): start, poll
# health until it succeeds (never a fixed sleep as a pass), run smoke,
# stop the server. Port 8902, isolated data dir.
# CHECK_DIR override (v1.7 audit): /tmp is a shared 512 MB tmpfs that
# other work can fill, which made this check fail with "disk is full"
# even though the app itself was fine. Point CHECK_DIR at workspace
# scratch when /tmp is constrained; default keeps the old behaviour.
set -e
cd "$(dirname "$0")/.."
CHECK_DIR="${CHECK_DIR:-/tmp/llama-rag-live}"
export API_PORT=8902 API_HOST=127.0.0.1
export DATABASE_URL="sqlite:///${CHECK_DIR}/app.db"
export CHROMA_DIR="${CHECK_DIR}/chroma" MODELS_DIR="${CHECK_DIR}/models"
mkdir -p "$CHECK_DIR"
rm -f "${CHECK_DIR}/app.db"
PY=./.venv/bin/python
if [ ! -x "$PY" ]; then PY=python3; fi
$PY -m uvicorn app.main:app --host 127.0.0.1 --port 8902 > "${CHECK_DIR}/server.log" 2>&1 &
PID=$!
trap "kill $PID 2>/dev/null || true" EXIT
for i in $(seq 1 30); do
  if curl -s http://127.0.0.1:8902/api/v1/health | grep -q '"status":"ok"'; then
    echo "health ok (poll $i)"
    break
  fi
  sleep 1
  if [ "$i" = "30" ]; then echo "HEALTH TIMEOUT"; tail -30 "${CHECK_DIR}/server.log"; exit 1; fi
done
$PY scripts/smoke_test.py http://127.0.0.1:8902
echo "CHECK PASSED"
