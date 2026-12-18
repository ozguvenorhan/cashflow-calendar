#!/usr/bin/env bash
# Starts the FastAPI backend (port 8000) and the Angular dev server (port 4200).
set -e
cd "$(dirname "$0")"
# Dev sign-in IDs come from the gitignored .env (empty/missing = sign-in off); never stored in the repo.
(set -a; [ -f .env ] && eval "$(grep -E '^AZURE_(TENANT|CLIENT)_ID=' .env)"; cd frontend && node scripts/write-env.mjs src/environments/environment.local.ts)
backend/.venv/bin/uvicorn app.main:app --app-dir backend --reload --port 8000 &
API_PID=$!
trap 'kill $API_PID 2>/dev/null' EXIT
(cd frontend && npx ng serve --port 4200)
