#!/usr/bin/env bash
# Start the clinic inbox on this machine: http://127.0.0.1:8020
set -euo pipefail
cd "$(dirname "$0")"

# Fully offline after the first model download: no Hugging Face calls at runtime.
export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
export TRANSFORMERS_OFFLINE="${TRANSFORMERS_OFFLINE:-1}"

if [ ! -d frontend/dist ]; then
  (cd frontend && npm install && npm run build)
fi

cd backend
exec uv run --quiet inbox-triage
