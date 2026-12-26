# Calendar App

Angular 21 frontend + Python (FastAPI / SQLAlchemy) backend + MySQL.

## Structure

```
backend/   FastAPI app (app/main.py), models, routers, token validation (app/auth.py), cash-flow math (app/cashflow.py); config in backend/.env
frontend/  Angular app; /api is proxied to http://localhost:8000 (proxy.conf.json)
start.sh   runs both (local dev)
docker-compose.yml, frontend/Dockerfile, backend/Dockerfile   Docker setup (see Docker)
```

## Setup

```bash
# backend
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
cp backend/.env.example backend/.env   # fill in DB_PASSWORD

# frontend
cd frontend && npm install
```

The backend creates the `calendar_app` database and its tables on startup if they don't exist.

## Sign-in (Microsoft Entra ID)

The app works out of the box **without** sign-in (everything belongs to one `local` user). To require
sign-in, with each person seeing only their own plans, accounts and cash flow:

1. **Entra admin center → App registrations → New registration.** Name it (e.g. "Planner"),
   *Single tenant*, and add a **Single-page application** redirect URI `http://localhost:4200`
   (add your production URL later).
2. **Expose an API.** Keep the default *Application ID URI* `api://<client-id>` and add a scope named
   `access_as_user` (admins and users can consent).
3. **Put the two IDs in both places** (Overview page → *Directory (tenant) ID* and *Application (client) ID*):
   - the root `.env` → `AZURE_TENANT_ID` / `AZURE_CLIENT_ID`. `./start.sh` and the Docker build copy them into the frontend
     (`frontend/src/environments/environment.local.ts`, generated and gitignored), so they never appear in the repo.
   - `backend/.env` → `AZURE_TENANT_ID` / `AZURE_CLIENT_ID` (for the API when run without Docker)

   Restart the app. Leaving them empty turns sign-in off again.
4. **Who may sign in:** only accounts listed in the app's own `users` table. A valid Microsoft sign-in
   from anyone else is refused (HTTP 403) and nothing is created for them. Manage the list from `backend/`:

   ```bash
   .venv/bin/python -m app.users list
   .venv/bin/python -m app.users add someone@example.com     # bound to their account on first sign-in
   .venv/bin/python -m app.users add <entra-object-id>
   .venv/bin/python -m app.users remove someone@example.com  # takes effect immediately; data is kept
   ```

   Adding by email is matched against the sign-in's email/username once, then tied to the person's
   object id, so a later change of the email claim can't hand their account to someone else.
5. **Move data you created before sign-in** (it belongs to user `local`) to your account. Sign in once
   first, then use your *Object ID* (Entra admin center → Users → you):

   ```bash
   cd backend
   .venv/bin/python -m app.assign_data <object-id>            # dry run
   .venv/bin/python -m app.assign_data <object-id> --apply    # move it
   ```

How it works: the login page signs in with a redirect (MSAL), every `/api` call carries the access
token, and the backend validates it (signature, tenant, audience, `access_as_user` scope) and filters
every query by the user's object id. Someone else's item looks exactly like a missing one (404).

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
- **Selling:** each purchase row has a **Sell** button. The popup shows the purchase date (the day the row was
  added) and the money put in, both editable, then asks for the **sell date** (today) and the **amount received**; the
  profit (received − put in, with %) is worked out as you type. The whole purchase is sold: it leaves the Stocks page and
  moves to the **Sold shares** page (`/sales`), which lists every sale (stock, shares, bought, sold, time held, put in,
  received, profit), totals them, can be narrowed to one stock, and lets you **edit** (shares, both dates, put in, received, and the account) or delete a record. Editing keeps the account's income item in step: it is changed, added or removed to match. Sales keep their own
  symbol and name, so unfollowing a stock doesn't remove them. A sale with no money put in has no profit and is left out of the totals.
  The popup can also **add the money to an account**: it creates a one-off income item ("Sold 10 NVDA") for the amount received
  on the sell date, so the balance and calendar include it. The sale remembers that item, and deleting the sale removes it too.
  The account must exist on the sell date and the amount must be above 0.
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
- **Near low, $1B+:** a second page (left menu, `/near-lows-1b`) with the same ranking over every NASDAQ company worth
  $1B or more (the list comes from NASDAQ's screener, one request). Both ranking pages have **Min** and **Max company size**
  selectors; Max defaults to *No maximum* (to $5B on the $1B+ page). Prices fill in gradually and are cached like the rest. While they download, the page shows the steps (connect and get the company list, download prices, ranking ready) with a live count, the source in use, and, when the market data service refuses or times out, its error with a **Try again now** button (`POST /api/stocks/discover/retry`). `GET /api/stocks/discover` returns this as `progress`.
- **Data:** NASDAQ's public website API (no key, prices delayed). It is fetched in the background a few stocks at a
  time and cached in MySQL (followed stocks refresh at most every 15 minutes, the NASDAQ-100 every 12 hours), so
  the first visit to Near 1-year low takes about a minute to fill.

## Encrypted money values

Account opening balances, cash-flow amounts, stock purchases and sales (shares, money put in and received) are encrypted before they reach
MySQL (`backend/app/crypto.py`, Fernet), so querying the tables shows `enc1:…` text. Names, dates and plan details are not encrypted.
Make a key with `python -m app.crypto` and set `DATA_ENCRYPTION_KEY` (`backend/.env`, or `.env` for Docker). On the next start
the server converts the columns to text and encrypts what is already stored. **Back the key up: without it the values can't be
read.** With no key set, values stay plain text. Encrypted values can't be summed or sorted in SQL (the app does that in Python).

## Docker

`docker-compose.yml` builds two images: `cashflow-ui` (nginx serving the built Angular app and proxying `/api/` to the API)
and `cashflow-api` (the FastAPI backend). Neither publishes a port; they join an existing reverse-proxy Docker network (`PROXY_NETWORK` in `.env`)
(nginx-proxy / acme-companion) that handles TLS and routes the hostname to `cashflow-ui`. MySQL runs outside Docker and is
reached as `host.docker.internal`. Copy [.env.deploy.example](.env.deploy.example) to `.env` and fill it in (the real `.env`
is gitignored): hostname, Let's Encrypt email, the two Entra IDs (baked into the frontend at build time) and the database
settings. Then `docker compose up -d --build`.

## Run

```bash
./start.sh
```

- App: http://localhost:4200
- API docs (Swagger): http://localhost:8000/docs

## API

| Method | Path | Description |
|---|---|---|
| GET | `/api/events?start=YYYY-MM-DD&end=YYYY-MM-DD` | Events overlapping the range |
| POST | `/api/events` | Create event (`kind`: `reminder` (default, never completed) or `action` (can be ticked done)) |
| PUT | `/api/events/{id}` | Update event |
| DELETE | `/api/events/{id}` | Delete event |
| GET/PUT | `/api/settings` | Your settings, kept with your account: `theme` (`auto` follows the system, `light`, `dark`), chosen with the switch in the top bar |
| GET/POST | `/api/accounts` | Money accounts (budget, savings, investment) with an opening balance and date |
| PUT/DELETE | `/api/accounts/{id}` | Update / delete (refused while cash-flow items use it) |
| GET/POST | `/api/cash-flows` | Income, expense and transfer rules (once/daily/weekly/monthly/yearly, every N) |
| PUT/DELETE | `/api/cash-flows/{id}` | Update / delete a rule |
| GET | `/api/cashflow/days?start=&end=` | End-of-day balance per account and the day's items, for each day |
| GET/POST | `/api/stocks/watchlist` | Stocks you follow (prices, five years of closes, purchases, value, profit) / follow a NASDAQ stock |
| DELETE | `/api/stocks/watchlist/{id}` | Stop following (deletes its purchases) |
| POST | `/api/stocks/watchlist/{id}/holdings` | Add a purchase: `shares` and optional `invested` (money put in) |
| PUT/DELETE | `/api/stocks/holdings/{id}` | Change / remove a purchase |
| POST | `/api/stocks/holdings/{id}/sell` | Sell a purchase: `purchased_on`, `sold_on`, optional `invested`, `proceeds` (money received), optional `account_id` (adds the money as income). Moves it to the sales record |
| GET | `/api/stocks/sales` | Your sales, newest first, with profit per sale and in total |
| PUT | `/api/stocks/sales/{id}` | Correct a sale (`shares`, `purchased_on`, `sold_on`, `invested`, `proceeds`, `account_id`); the account's income item is updated, added or removed to match |
| DELETE | `/api/stocks/sales/{id}` | Delete a sales record (and the income item it added to an account) |
| GET | `/api/stocks/discover?universe=&min_market_cap=&max_market_cap=&sectors=&page=&page_size=&years=` | `universe` is `nasdaq100` (default) or `nasdaq1b` (all NASDAQ companies worth $1B+). The universe, closest to its low over `years` (1–5, default 1) first, one page at a time, with sectors (repeat `sectors=` to choose several) and your follow state |
| GET | `/api/stocks/search?q=` | Find a NASDAQ stock by name or symbol |
| POST | `/api/stocks/refresh` | Re-fetch your followed stocks now |

## Cash flow

- Each account has a starting balance on a date; balances are calculated from that day on.
- Monthly items on the 29th–31st fall on the last day of shorter months; yearly items on Feb 29 fall on Feb 28.
- Backend tests (recurrence/balance math, sign-in, stocks): `cd backend && .venv/bin/python -m pytest -q tests`
- Frontend tests (chart-range maths): `cd frontend && npx ng test --watch=false`
