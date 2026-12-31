#!/usr/bin/env bash
set -e

echo "Building React frontend..."
npm run build

echo "Starting Quantum Scheduler v6.0 on port ${PORT:-8000}..."
echo "Open the forwarded port 8000 URL in Codespaces to test the full app."
exec uvicorn backend.main:app --host 0.0.0.0 --port "${PORT:-8000}"
