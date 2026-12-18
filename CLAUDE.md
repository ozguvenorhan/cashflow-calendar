# Cashflow Calendar (desktop edition, branch `deskapp`)

Desktop app: Electron shell (`desktop/`) + Angular 21 frontend (`frontend/`) + FastAPI/SQLAlchemy backend (`backend/`) on SQLite.
**Read [README.md](README.md) first**: structure, data location, releases, stocks behavior, API table.

## Branches (important)

- `main` is the separate **web version** (MySQL, Microsoft sign-in). Never merge `deskapp` into `main`, never push to `main` from here.
- `deskapp` has no sign-in (one built-in user, `desktop`), no Docker/nginx/deploy files, and no MySQL.
- Never commit or push unless asked. A pushed `v*` tag starts the release workflow and publishes installers to GitHub Releases.

## Develop and test

- Run in a browser: `./start.sh` (API :8000, app :4200; data in `backend/data/planner.db`).
- Backend tests: `cd backend && .venv/bin/python -m pytest -q tests`
- Frontend tests: `cd frontend && npx ng test --watch=false`
- Packaged build check: see "Build locally" in the README. The backend binary is made with PyInstaller from `backend/desktop_main.py`.

## Conventions

- Keep the database tables identical to the web version (`backend/app/models.py`). New columns on existing tables go in
  `NEW_COLUMNS` in `backend/app/database.py` so installed apps upgrade their SQLite file at start.
- Keep `desktop/package.json` `version` equal to the release tag.
- Update the README when behavior, API routes or the release process change.
