"""Prices and company facts from NASDAQ's public website API (no key needed).

The parsing functions are plain functions over the JSON so they can be tested offline. The
client is the only code that touches the network.
"""

import logging
import re
import time
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

import httpx

BASE_URL = "https://api.nasdaq.com/api"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.nasdaq.com",
    "Referer": "https://www.nasdaq.com/",
}
log = logging.getLogger("marketdata")
HISTORY_DAYS = 370  # a bit over a year, so the first trading day of the year is included


class MarketDataError(Exception):
    """The market data service failed or answered with something unusable."""


class NotSupported(MarketDataError):
    """This provider can't do that call at all (not a sign that it is down)."""


def parse_money(text: object) -> Decimal | None:
    """'$1,234.50' -> Decimal('1234.50'); 'N/A' or junk -> None."""
    cleaned = re.sub(r"[$,\s]", "", str(text or ""))
    if not cleaned or cleaned.upper() == "N/A":
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def clean_company_name(name: str) -> str:
    """'NVIDIA Corporation Common Stock' -> 'NVIDIA Corporation'."""
    cleaned = re.sub(
        r"\s+(Class [A-Z] )?(Common Stock|Ordinary Shares?|Common Shares?|Capital Stock)\b.*$",
        "",
        name.strip(),
        flags=re.IGNORECASE,
    )
    return cleaned or name.strip()


def parse_history(payload: dict) -> list[tuple[date, Decimal]]:
    """Daily closes, oldest first."""
    rows = (((payload.get("data") or {}).get("tradesTable") or {}).get("rows")) or []
    closes: dict[date, Decimal] = {}
    for row in rows:
        close = parse_money(row.get("close"))
        try:
            day = datetime.strptime(str(row.get("date")), "%m/%d/%Y").date()
        except ValueError:
            continue
        if close is not None and close > 0:
            closes[day] = close
    return sorted(closes.items())


def parse_info(payload: dict) -> dict | None:
    """Company facts, or None when NASDAQ doesn't know the symbol."""
    data = payload.get("data")
    if not data or (payload.get("status") or {}).get("rCode") not in (None, 200):
        return None
    exchange = str(data.get("exchange") or "")
    return {
        "symbol": str(data.get("symbol") or "").upper(),
        "name": clean_company_name(str(data.get("companyName") or "")),
        "exchange": exchange,
        "is_nasdaq": bool(data.get("isNasdaqListed")) or exchange.upper().startswith("NASDAQ"),
        "is_nasdaq100": bool(data.get("isNasdaq100")),
    }


def parse_nasdaq100(payload: dict) -> list[dict]:
    rows = (((payload.get("data") or {}).get("data") or {}).get("rows")) or []
    members = []
    for row in rows:
        symbol = str(row.get("symbol") or "").strip().upper()
        if not symbol:
            continue
        cap = parse_money(row.get("marketCap"))
        members.append(
            {
                "symbol": symbol,
                "name": clean_company_name(str(row.get("companyName") or symbol)),
                "market_cap": float(cap) if cap else None,
            }
        )
    return members


def parse_screener(payload: dict, min_market_cap: float = 0) -> list[dict]:
    """Every NASDAQ stock the screener lists with a market cap of at least `min_market_cap`."""
    rows = (((payload.get("data") or {}).get("table") or {}).get("rows")) or (
        ((payload.get("data") or {}).get("rows")) or []
    )
    members = []
    for row in rows:
        symbol = str(row.get("symbol") or "").strip().upper()
        cap = parse_money(row.get("marketCap"))
        if not symbol or not re.fullmatch(r"[A-Z0-9.\-]{1,10}", symbol) or not cap or float(cap) < min_market_cap:
            continue
        members.append(
            {
                "symbol": symbol,
                "name": clean_company_name(str(row.get("name") or symbol)),
                "market_cap": float(cap),
                "sector": str(row.get("sector") or "").strip(),
                "industry": str(row.get("industry") or "").strip(),
            }
        )
    return members


def parse_quote_date(text: object) -> date | None:
    """'Dec 14, 2026 4:20 PM ET', 'Closed at Dec 14, 2026 4:00 PM ET' or 'Dec 14, 2026' -> a date."""
    found = re.search(r"([A-Za-z]{3})[a-z]*\.? (\d{1,2}), (\d{4})", str(text or ""))
    if not found:
        return None
    try:
        return datetime.strptime(" ".join(found.groups()), "%b %d %Y").date()
    except ValueError:
        return None


def parse_quote_list(payload: dict) -> dict[str, tuple[float, date | None]]:
    """Latest price of every NASDAQ-100 member from the one list NASDAQ serves."""
    data = payload.get("data") or {}
    day = parse_quote_date(data.get("date"))
    quotes = {}
    for row in (data.get("data") or {}).get("rows") or []:
        price = parse_money(row.get("lastSalePrice"))
        symbol = str(row.get("symbol") or "").strip().upper()
        if symbol and price is not None and price > 0:
            quotes[symbol] = (float(price), day)
    return quotes


def parse_quote(payload: dict) -> tuple[float, date | None] | None:
    """Latest price of one stock (extended hours included) and the market day it belongs to."""
    data = payload.get("data") or {}
    primary = data.get("primaryData") or {}
    price = parse_money(primary.get("lastSalePrice"))
    if price is None or price <= 0:
        return None
    return float(price), parse_quote_date(primary.get("lastTradeTimestamp"))


def parse_profile(payload: dict) -> dict | None:
    """NASDAQ's own sector and industry for a company (None when it has no profile)."""
    data = payload.get("data")
    if not data:
        return None

    def value(key: str) -> str:
        return str((data.get(key) or {}).get("value") or "").strip()

    sector, industry = value("Sector"), value("Industry")
    return {"sector": sector, "industry": industry} if sector or industry else None


def parse_search(payload: dict) -> list[dict]:
    """NASDAQ-listed stocks only: the search also returns ETFs, notes, warrants and NYSE names."""
    hits = payload.get("data") or []
    return [
        {"symbol": str(h["symbol"]).upper(), "name": clean_company_name(str(h.get("name") or ""))}
        for h in hits
        if str(h.get("asset", "")).upper() == "STOCKS"
        and h.get("symbol")
        and str(h.get("exchange", "")).upper().startswith("NASDAQ")
        and not re.search(r"warrant|right|unit", str(h.get("subCategory") or ""), re.IGNORECASE)
    ]


class NasdaqClient:
    """Thin, polite HTTP client: retries with backoff when NASDAQ says 'slow down'."""

    name = "NASDAQ"
    cooldown = 600  # seconds to leave it alone after a failure (a timed-out call costs over a minute)

    def __init__(self, client: httpx.Client | None = None, retries: int = 3, pause: float = 1.5):
        self._http = client or httpx.Client(headers=_HEADERS, timeout=25, follow_redirects=True)
        self._retries = retries
        self._pause = pause

    def _get(self, path: str, params: dict | None = None) -> dict:
        last: Exception | None = None
        for attempt in range(self._retries):
            try:
                response = self._http.get(f"{BASE_URL}{path}", params=params)
                if response.status_code in (429, 500, 502, 503, 504):
                    raise MarketDataError(f"HTTP {response.status_code}")
                response.raise_for_status()
                return response.json()
            except (httpx.HTTPError, ValueError, MarketDataError) as exc:
                last = exc
                time.sleep(self._pause * (attempt + 1))
        raise MarketDataError(f"NASDAQ request failed for {path}: {last}")

    def info(self, symbol: str) -> dict | None:
        return parse_info(self._get(f"/quote/{symbol}/info", {"assetclass": "stocks"}))

    def history(self, symbol: str, days: int = HISTORY_DAYS) -> list[tuple[date, Decimal]]:
        end = date.today()
        payload = self._get(
            f"/quote/{symbol}/historical",
            {
                "assetclass": "stocks",
                "fromdate": (end - timedelta(days=days)).isoformat(),
                "todate": end.isoformat(),
                "limit": 9999,
            },
        )
        return parse_history(payload)

    def quote(self, symbol: str) -> tuple[float, date | None] | None:
        return parse_quote(self._get(f"/quote/{symbol}/info", {"assetclass": "stocks"}))

    def nasdaq100_quotes(self) -> dict[str, tuple[float, date | None]]:
        return parse_quote_list(self._get("/quote/list-type/nasdaq100"))

    def profile(self, symbol: str) -> dict | None:
        return parse_profile(self._get(f"/company/{symbol}/company-profile"))

    def nasdaq100(self) -> list[dict]:
        return parse_nasdaq100(self._get("/quote/list-type/nasdaq100"))

    def screener(self, min_market_cap: float = 0) -> list[dict]:
        """All NASDAQ-listed stocks (one request) worth at least `min_market_cap`."""
        payload = self._get("/screener/stocks", {"tableonly": "true", "limit": 25000, "exchange": "NASDAQ"})
        return parse_screener(payload, min_market_cap)

    def search(self, query: str) -> list[dict]:
        # 50 is the most the service allows; ETFs come first, so ask for plenty and filter.
        return parse_search(self._get("/autocomplete/slookup/50", {"search": query}))


class FallbackClient:
    """Tries each provider in order and uses the first that answers.

    A provider that fails is left alone for its `cooldown`, so a dead one costs a single slow
    attempt rather than one for every stock. While every provider is cooling down, calls fail
    at once instead of waiting on timeouts; the callers retry later. 'Unknown symbol' (an
    empty answer) is not a failure.
    """

    COOLDOWN = 300  # seconds, for providers that don't set their own

    def __init__(self, providers: list, cooldown: float | None = None):
        self.providers = providers
        self._cooldown = self.COOLDOWN if cooldown is None else cooldown
        self._down: dict[int, float] = {}
        self.last_used: str | None = None

    def reset(self) -> None:
        """Try every source again at once (the user pressed Retry)."""
        self._down.clear()

    def _cooldown_of(self, provider) -> float:
        return self._cooldown if self._cooldown != self.COOLDOWN else getattr(provider, "cooldown", self._cooldown)

    def _order(self) -> list:
        now = time.monotonic()
        return [
            p
            for i, p in enumerate(self.providers)
            if self._down.get(i, -1e9) + self._cooldown_of(p) <= now
        ]

    def _call(self, method: str, *args, **kwargs):
        errors: list[str] = []
        order = self._order()
        if not order:
            raise MarketDataError("every market data source failed a moment ago; trying again soon")
        for provider in order:
            try:
                result = getattr(provider, method)(*args, **kwargs)
            except NotSupported as exc:
                errors.append(f"{provider.name}: {exc}")
                continue
            except MarketDataError as exc:
                self._down[self.providers.index(provider)] = time.monotonic()
                log.warning("%s failed (%s); trying the next source", provider.name, exc)
                errors.append(f"{provider.name}: {exc}")
                continue
            self._down.pop(self.providers.index(provider), None)
            if provider.name != self.last_used:
                log.info("Market data now comes from %s", provider.name)
                self.last_used = provider.name
            return result
        raise MarketDataError("; ".join(errors) or f"no provider for {method}")

    def history(self, *args, **kwargs):
        return self._call("history", *args, **kwargs)

    def quote(self, *args, **kwargs):
        return self._call("quote", *args, **kwargs)

    def info(self, *args, **kwargs):
        return self._call("info", *args, **kwargs)

    def profile(self, *args, **kwargs):
        return self._call("profile", *args, **kwargs)

    def search(self, *args, **kwargs):
        return self._call("search", *args, **kwargs)

    def nasdaq100_quotes(self):
        return self._call("nasdaq100_quotes")

    def nasdaq100(self):
        return self._call("nasdaq100")

    def screener(self, *args, **kwargs):
        return self._call("screener", *args, **kwargs)
