# Cashflow Calendar

Calendar / cash-flow / stocks planner. Angular 21 frontend (`frontend/`), FastAPI + SQLAlchemy backend (`backend/`), MySQL.
**Read [README.md](README.md) first**: structure, sign-in, stocks behavior, API table, Docker.

## Deployment

- Docker setup: see the "Docker" section of the README. Secrets live in the gitignored `.env`; never print, commit or send them anywhere.
- Never push, merge or commit unless asked.

## Local dev and tests

- Run: `./start.sh` (API :8000, app :4200).
- Backend tests: `cd backend && .venv/bin/python -m pytest -q tests`
- Frontend tests: `cd frontend && npx ng test --watch=false`

## Conventions

- Every query is filtered by the signed-in user's object id; someone else's item must look like a missing one (404).
- Frontend `environment` values (Azure IDs) are baked in at build time; backend reads them from `.env`.
- Update the README when behavior, API routes or deployment change.
