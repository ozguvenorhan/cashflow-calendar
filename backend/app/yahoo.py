"""Yahoo Finance's public chart API: the fallback when NASDAQ doesn't answer.

Like marketdata.py, the parsing is plain functions over JSON (testable offline) and the client
is the only code that touches the network. It offers the same calls as NasdaqClient. What Yahoo
can't give without a login (the whole NASDAQ-100 in one request, market caps) raises
NotSupported, so the next provider is tried and nothing is marked as broken.
"""

import threading
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx

from .marketdata import MarketDataError, NotSupported, clean_company_name

NY = ZoneInfo("America/New_York")
# Yahoo answers 429 to some User-Agent strings (curl's, the usual full Safari one) and not to
# others, however slowly you go. This short one works; if 429s ever return, look here first.
_HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh) Safari/605.1.15", "Accept": "application/json"}
HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")


def yahoo_symbol(symbol: str) -> str:
    """Share classes are written BRK-B at Yahoo, BRK.B elsewhere."""
    return symbol.upper().replace(".", "-")


def _result(payload: dict) -> dict:
    results = ((payload.get("chart") or {}).get("result")) or []
    if not results:
        raise MarketDataError("no chart data")
    return results[0]


def _day(timestamp: int) -> date:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).astimezone(NY).date()


def parse_chart_history(payload: dict, now: datetime | None = None) -> list[tuple[date, Decimal]]:
    """Daily closes, oldest first. A bar for a day that hasn't finished yet is left out."""
    result = _result(payload)
    closes = (((result.get("indicators") or {}).get("quote")) or [{}])[0].get("close") or []
    et_now = (now or datetime.now(timezone.utc)).astimezone(NY)
    unfinished = et_now.date() if et_now.hour < 17 else None  # NASDAQ's close is final shortly after 16:00
    rows: dict[date, Decimal] = {}
    for timestamp, close in zip(result.get("timestamp") or [], closes):
        day = _day(timestamp)
        if close is None or close <= 0 or day == unfinished:
            continue
        rows[day] = Decimal(str(round(close, 4)))
    return sorted(rows.items())


def parse_chart_quote(payload: dict) -> tuple[float, date | None] | None:
    meta = _result(payload).get("meta") or {}
    price = meta.get("regularMarketPrice")
    if not price or price <= 0:
        return None
    stamp = meta.get("regularMarketTime")
    return float(price), _day(stamp) if stamp else None


def parse_chart_info(payload: dict) -> dict | None:
    meta = _result(payload).get("meta") or {}
    if not meta.get("symbol") or meta.get("instrumentType") not in (None, "EQUITY"):
        return None
    exchange = str(meta.get("fullExchangeName") or meta.get("exchangeName") or "")
    return {
        "symbol": str(meta["symbol"]).upper(),
        "name": clean_company_name(str(meta.get("longName") or meta.get("shortName") or meta["symbol"])),
        "exchange": exchange,
        "is_nasdaq": exchange.lower().startswith("nasdaq"),
    }  # no "is_nasdaq100": Yahoo doesn't say, so what is stored stays


def parse_search_hits(payload: dict) -> list[dict]:
    """NASDAQ-listed stocks only (Yahoo's exchange code for them is NMS, NGM or NCM)."""
    return [
        {"symbol": str(q["symbol"]).upper().replace("-", "."), "name": clean_company_name(str(q.get("longname") or q.get("shortname") or ""))}
        for q in payload.get("quotes") or []
        if q.get("quoteType") == "EQUITY" and q.get("symbol") and str(q.get("exchange")) in ("NMS", "NGM", "NCM")
    ]


def parse_search_profile(payload: dict, symbol: str) -> dict | None:
    for q in payload.get("quotes") or []:
        if str(q.get("symbol", "")).upper() == yahoo_symbol(symbol):
            sector, industry = str(q.get("sector") or "").strip(), str(q.get("industry") or "").strip()
            return {"sector": sector, "industry": industry} if sector or industry else None
    return None


class YahooClient:
    name = "Yahoo"
    cooldown = 120  # its rate limit (429) clears within a minute or two

    def __init__(
        self, client: httpx.Client | None = None, retries: int = 2, pause: float = 1.0, spacing: float = 0.4
    ):
        self._http = client or httpx.Client(headers=_HEADERS, timeout=15, follow_redirects=True)
        self._retries = retries
        self._pause = pause
        # Yahoo answers 429 to anyone going faster than a few requests a second.
        self._spacing = spacing
        self._gate = threading.Lock()
        self._next_at = 0.0

    def _wait_turn(self) -> None:
        with self._gate:
            now = time.monotonic()
            wait = self._next_at - now
            self._next_at = max(now, self._next_at) + self._spacing
        if wait > 0:
            time.sleep(wait)

    def _get(self, path: str, params: dict) -> dict:
        last: Exception | None = None
        for attempt in range(self._retries):
            host = HOSTS[attempt % len(HOSTS)]  # the second try goes to the other host
            self._wait_turn()
            try:
                response = self._http.get(f"https://{host}{path}", params=params)
                if response.status_code in (429, 500, 502, 503, 504):
                    raise MarketDataError(f"HTTP {response.status_code}")
                if response.status_code == 404:
                    return {}
                response.raise_for_status()
                return response.json()
            except (httpx.HTTPError, ValueError, MarketDataError) as exc:
                last = exc
                time.sleep(self._pause * (attempt + 1))
        raise MarketDataError(f"Yahoo request failed for {path}: {last}")

    def _chart(self, symbol: str, **params) -> dict:
        return self._get(f"/v8/finance/chart/{yahoo_symbol(symbol)}", {"interval": "1d", **params})

    def history(self, symbol: str, days: int = 370) -> list[tuple[date, Decimal]]:
        now = int(time.time())
        payload = self._chart(symbol, period1=now - days * 86400, period2=now + 86400)
        return parse_chart_history(payload) if payload else []

    def quote(self, symbol: str) -> tuple[float, date | None] | None:
        payload = self._chart(symbol, range="1d")
        return parse_chart_quote(payload) if payload else None

    def info(self, symbol: str) -> dict | None:
        payload = self._chart(symbol, range="1d")
        return parse_chart_info(payload) if payload else None

    def profile(self, symbol: str) -> dict | None:
        payload = self._get("/v1/finance/search", {"q": symbol, "quotesCount": 6, "newsCount": 0})
        return parse_search_profile(payload, symbol)

    def search(self, query: str) -> list[dict]:
        return parse_search_hits(self._get("/v1/finance/search", {"q": query, "quotesCount": 20, "newsCount": 0}))

    def nasdaq100_quotes(self) -> dict[str, tuple[float, date | None]]:
        raise NotSupported("Yahoo has no one-request list of the NASDAQ-100")

    def nasdaq100(self) -> list[dict]:
        raise NotSupported("Yahoo doesn't list the NASDAQ-100 members")

    def screener(self, min_market_cap: float = 0) -> list[dict]:
        raise NotSupported("Yahoo's screener needs a login")
