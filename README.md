# Cashflow Calendar (desktop edition)

A desktop app (Windows / macOS) for a calendar, cash flow and stocks. Angular 21 frontend + Python
(FastAPI / SQLAlchemy) backend + **SQLite**, packaged with Electron. Everything runs on your computer; there is
no server, no sign-in and no hosting cost. Updates come from GitHub Releases.

This is the `deskapp` branch. `main` is the web version (MySQL, Microsoft sign-in, Docker); don't merge this branch into `main`.

## Structure

```
backend/    FastAPI app (app/main.py), models, routers, cash-flow math (app/cashflow.py); desktop_main.py is the packaged entry point
frontend/   Angular app; /api is proxied to http://localhost:8000 during development (proxy.conf.json)
desktop/    Electron shell (main.js): starts the backend on a free local port, opens a window, checks for updates
.github/workflows/release.yml   builds the installers and publishes a GitHub Release when a version tag is pushed
start.sh    development: backend + Angular dev server in a browser
```

## No sign-in, one user

There is no authentication. Everything belongs to one built-in user, `desktop`, created on first start with a
common "Budget" account. The database tables are the same as in the web version, so the models are unchanged.
The backend only listens on `127.0.0.1`.

## Where the data is

One SQLite file, `planner.db`, in the app's data folder:

- macOS: `~/Library/Application Support/Cashflow Calendar/`
- Windows: `%APPDATA%\Cashflow Calendar\`

Back it up by copying that file while the app is closed. Updating the app keeps it. Columns added by newer versions
are added automatically at start (`add_missing_columns` in `backend/app/database.py`; list new ones in `NEW_COLUMNS`).

## Releases and updates

1. Raise `version` in `desktop/package.json` (e.g. `0.1.1`), commit and push.
2. Tag and push: `git tag v0.1.1 && git push origin v0.1.1`.
3. GitHub Actions builds the Windows and macOS installers and attaches them to a GitHub Release.
4. Installed apps check that release at start (`electron-updater`), download the new version and install it on quit.

Things to know:
- The installers are **not code-signed**. Windows shows a SmartScreen warning on first install. On macOS you must
  right-click → Open the first time, and automatic updates need a signed and notarized app (Apple Developer account,
  $99/year); until then, macOS users reinstall from the Releases page.
- The release downloads only work for other people if the repository (or its releases) is public.
- `desktop/package.json` → `build.publish` names the GitHub owner and repo used for updates.

## Build locally

```bash
cd frontend && npm install && npm run build                 # the Angular app
cd ../backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pyinstaller
.venv/bin/pyinstaller --noconfirm --name planner-backend --collect-submodules uvicorn --collect-data tzdata --hidden-import app.main desktop_main.py
cd ../desktop && npm install && npx electron-builder --dir  # unpacked app in desktop/dist/
```

The app you just built is `desktop/dist/mac-arm64/Cashflow Calendar.app` (run it with `open "desktop/dist/mac-arm64/Cashflow Calendar.app"`; Apple Silicon Macs).
To try the shell without packaging (needs `backend/.venv` and a built frontend): `cd desktop && npm install && npm start`.

## Stocks

The **Stocks** page (left menu) follows NASDAQ stocks, tracks what you own and your profit, and charts each price.
The **Near 1-year low** page ranks the NASDAQ-100 by how close each price is to its low of the chosen chart range (1 year by default; 2–5 years via the same range control). Companies without that much history are left out of a longer range.

- **My stocks:** each card shows the price, a chart, the low/high of the chart's range, and where today's price
  sits between them. A new user starts out following Anthropic (`ANT`) and NVIDIA (`NVDA`). Hover the chart (or
  use the arrow keys) for any day; "Show table" lists every close.
- **Chart range:** 1, 2, 3, 4 or 5 years (a control on both the Stocks and the Near 1-year low page; 1 year is the
  default). It is one shared setting remembered on this computer: change it on either page and the other follows. The range bar and the "% of the way up the range" figures follow the chosen range. Followed stocks and the
  NASDAQ-100 keep five years of closing prices.
- **My shares:** every purchase is its own row with the **shares** and the **money you put in**. Add as many
  rows as you like with "+ Add shares". Each row shows what it's worth now and its profit; each card and the
  page total add them up. A row with no money entered counts toward the value but not the profit (the page says so).
  Unfollowing a stock deletes its purchases, after asking.
- **Where today's price sits:** `(price − low) / (high − low)`, so a low of $50, a high of $70 and a price of
  $52 is 10% of the way up the range, 4% above the low. Low and high are the lowest and highest *closing*
  prices of the range (the same numbers the chart draws). A company with less history than the range, like
  Anthropic (listed Nov 2026), says so on its card.
- **Sectors:** every stock carries groups such as AI, Chips, Software & cloud, Health care or Energy & power, and a
  company can be in several (NVIDIA is AI and Chips). They are investing themes assigned by hand in
  `backend/app/sectors.py` (NASDAQ's own labels have no "AI"), so edit `CURATED` there to change one. A stock that
  isn't listed there gets a guess from NASDAQ's own sector and industry, fetched once. Cards show them as info.
- **Near 1-year low:** the NASDAQ-100 (the 100 largest non-financial NASDAQ companies), closest to the low first,
  10 per page (also 20 or 50), with a company-size filter (default $100B or more) and a **Sector** filter: choose
  one or more groups and it lists companies in any of them (the buttons show how many companies each would add). Companies you follow stay in
  the list, marked "Following", and their button becomes **Unfollow**. Only companies with about a year of history
  are ranked. It's a screen, not advice: a stock near its low isn't necessarily cheap.
- **NASDAQ-100 list:** the app ships with a built-in copy of the members (`backend/app/nasdaq100_seed.py`, a snapshot
  of Dec 2026), so Near 1-year low works on first start and when NASDAQ's list endpoint is slow or down. Whenever
  NASDAQ answers, its own list replaces the built-in one (retried every 10 minutes). Refresh the snapshot by editing that file.
- **Data:** NASDAQ's public website API, with Yahoo as a fallback (no key, prices delayed). It is fetched in the background a few stocks at a
  time and cached in the SQLite database (followed stocks refresh at most every 15 minutes, the NASDAQ-100 every 12 hours), so
  the first visit to Near 1-year low takes about a minute to fill.

## Develop

```bash
./start.sh
```

- App: http://localhost:4200 (Angular dev server, proxies `/api` to the backend)
- API docs (Swagger): http://localhost:8000/docs
- Data goes to `backend/data/planner.db` (set `DATA_DIR` to change it).

## API

| Method | Path | Description |
|---|---|---|
| GET | `/api/events?start=YYYY-MM-DD&end=YYYY-MM-DD` | Events overlapping the range |
| POST | `/api/events` | Create event |
| PUT | `/api/events/{id}` | Update event |
| DELETE | `/api/events/{id}` | Delete event |
| GET | `/api/notes?start=&end=` | Day notes in the range |
| PUT | `/api/notes/{date}` | Create/replace a day's note (empty content deletes it) |
| GET/POST | `/api/accounts` | Money accounts (budget, savings, investment) with an opening balance and date |
| PUT/DELETE | `/api/accounts/{id}` | Update / delete (refused while cash-flow items use it) |
| GET/POST | `/api/cash-flows` | Income, expense and transfer rules (once/daily/weekly/monthly/yearly, every N) |
| PUT/DELETE | `/api/cash-flows/{id}` | Update / delete a rule |
| GET | `/api/cashflow/days?start=&end=` | End-of-day balance per account and the day's items, for each day |
| GET/POST | `/api/stocks/watchlist` | Stocks you follow (prices, five years of closes, purchases, value, profit) / follow a NASDAQ stock |
| DELETE | `/api/stocks/watchlist/{id}` | Stop following (deletes its purchases) |
| POST | `/api/stocks/watchlist/{id}/holdings` | Add a purchase: `shares` and optional `invested` (money put in) |
| PUT/DELETE | `/api/stocks/holdings/{id}` | Change / remove a purchase |
| GET | `/api/stocks/discover?min_market_cap=&sectors=&page=&page_size=&years=` | The NASDAQ-100, closest to its low over `years` (1–5, default 1) first, one page at a time, with sectors (repeat `sectors=` to choose several) and your follow state |
| GET | `/api/stocks/search?q=` | Find a NASDAQ stock by name or symbol |
| POST | `/api/stocks/refresh` | Re-fetch your followed stocks now |

## Cash flow

- Each account has a starting balance on a date; balances are calculated from that day on.
- Monthly items on the 29th–31st fall on the last day of shorter months; yearly items on Feb 29 fall on Feb 28.
- Backend tests (recurrence/balance math, desktop user, stocks): `cd backend && .venv/bin/python -m pytest -q tests`
- Frontend tests (chart-range maths): `cd frontend && npx ng test --watch=false`
