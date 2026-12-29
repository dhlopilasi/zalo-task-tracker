#!/usr/bin/env bash
# Chạy server nhận tin (127.0.0.1:8765, kèm nhắc việc) và giao diện Streamlit (127.0.0.1:8501).
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python
mkdir -p data
"$PY" ingest_server.py >> data/ingest.log 2>&1 &
INGEST_PID=$!
trap 'kill $INGEST_PID 2>/dev/null' EXIT
echo "Server nhận tin: http://127.0.0.1:8765 (log: data/ingest.log)"
echo "Giao diện:       http://127.0.0.1:8501"
echo "Giao diện mới:   http://127.0.0.1:8765/"
.venv/bin/streamlit run app.py --server.address=127.0.0.1 --server.port=8501 --server.headless=true
