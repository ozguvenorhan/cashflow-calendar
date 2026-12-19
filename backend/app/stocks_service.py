"""Stock watchlists, cached prices, and the "near its 1-year low" ranking.

Prices come from NASDAQ (see marketdata.py), are fetched in the background a few at a time,
and are cached in MySQL so pages open instantly.
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from datetime import time as clock_time
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from .database import SessionLocal
from .marketdata import _HEADERS as NASDAQ_HEADERS
from .marketdata import FallbackClient, MarketDataError, NasdaqClient
from .yahoo import YahooClient
from .models import FetchState, JobRun, StockInfo, StockPrice, WatchItem
from .sectors import CURATED, THEMES, tags_for

log = logging.getLogger("stocks")

WATCH_TTL = timedelta(minutes=15)  # followed stocks: refresh at most this often
UNIVERSE_TTL = timedelta(hours=12)  # the NASDAQ-100: prices move once a day, so be gentle
RETRY_AFTER = 600  # seconds to leave a failing symbol alone
YEAR_DAYS = 365
LONG_YEARS = 5  # followed stocks keep five years of closes for the longer chart ranges
MIN_DAYS_FOR_RANKING = 200  # about a year of trading days; shorter histories say little about "the range"
STARTER_STOCKS = [("ANT", "Anthropic"), ("NVDA", "NVIDIA")]
SPARK_POINTS = 64

_client: NasdaqClient | None = None
_universe_checked = False
_broad_checked = False
BROAD_MIN_CAP = 1e9  # the "NASDAQ $1B+" ranking: every NASDAQ company worth at least this
UNIVERSES = ("nasdaq100", "nasdaq1b")
# Downloads run in parallel, but writing to the database takes turns: concurrent writers of the
# same tables deadlock on MySQL, and two threads can both try to create the same stock row.
write_lock = threading.RLock()


class FetchStatus:
    """What the background downloads report, kept in the database (not memory).

    The page shows it again after the user leaves and comes back, and after a server restart.
    Writing it is best effort: a problem here must never stop a download.
    """

    def _session(self):
        return refresher.session_factory()

    def _put(self, key: str, value: str) -> None:
        try:
            with write_lock, self._session() as db:
                row = db.get(FetchState, key)
                if not value:
                    if row is not None:
                        db.delete(row)
                else:
                    row = row or FetchState(key=key)
                    db.add(row)
                    row.value, row.updated_at = value[:500], utcnow()
                db.commit()
        except Exception:
            log.warning("Could not save the download status", exc_info=True)

    def list_failed(self, universe: str, message: str) -> None:
        self._put(f"list_error:{universe}", message)

    def list_ok(self, universe: str) -> None:
        self._put(f"list_error:{universe}", "")

    def list_error(self, db: Session, universe: str) -> str | None:
        row = db.get(FetchState, f"list_error:{universe}")
        return row.value if row else None

    def price_ok(self, symbol: str) -> None:
        self._mark(symbol, None)

    def price_failed(self, symbol: str, message: str) -> None:
        self._mark(symbol, message)

    def _mark(self, symbol: str, message: str | None) -> None:
        try:
            with write_lock, self._session() as db:
                info = db.get(StockInfo, symbol)
                if info is None or (message is None and info.fetch_failed_at is None):
                    return
                info.fetch_failed_at = None if message is None else utcnow()
                info.fetch_error = (message or "")[:200]
                db.commit()
        except Exception:
            log.warning("Could not save the download status", exc_info=True)


fetch_status = FetchStatus()


def market_client() -> NasdaqClient:
    global _client
    if _client is None:
        # NASDAQ first; if it is down or refuses us, Yahoo. Add further sources to this list.
        # NASDAQ gets shorter timeouts here: a dead NASDAQ should hand over to Yahoo in seconds.
        nasdaq = NasdaqClient(httpx.Client(headers=NASDAQ_HEADERS, timeout=15, follow_redirects=True), retries=2)
        _client = FallbackClient([nasdaq, YahooClient()])
    return _client


def set_market_client(client: NasdaqClient | None) -> None:
    """Swap the market data client (tests use a fake)."""
    global _client
    _client = client


_search_cache: dict[str, tuple[float, list[dict]]] = {}
SEARCH_TTL = 600  # seconds


def cached_search(query: str) -> list[dict]:
    """Stock search results, remembered for a few minutes (NASDAQ's search takes 1-2 seconds)."""
    key = query.strip().lower()
    hit = _search_cache.get(key)
    if hit and time.monotonic() - hit[0] < SEARCH_TTL:
        return hit[1]
    results = market_client().search(query)[:8]
    if len(_search_cache) > 200:
        _search_cache.clear()
    _search_cache[key] = (time.monotonic(), results)
    return results


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---- the numbers --------------------------------------------------------------------------

def position_in_range(price: float, low: float, high: float) -> float:
    """0 = at the 1-year low, 1 = at the 1-year high (0 when the range is flat)."""
    return (price - low) / (high - low) if high > low else 0.0


def compute_stats(closes: list[tuple[date, float]]) -> dict | None:
    """Low, high, current position and day change from daily closes."""
    if not closes:
        return None
    closes = sorted(closes)
    as_of, price = closes[-1]
    prev = closes[-2][1] if len(closes) > 1 else None
    low_day, low = min(closes, key=lambda p: (p[1], p[0]))
    high_day, high = max(closes, key=lambda p: (p[1], -p[0].toordinal()))
    return {
        "price": price,
        "prev_close": prev,
        "low": low,
        "high": high,
        "low_date": low_day,
        "high_date": high_day,
        "first_day": closes[0][0],
        "n_days": len(closes),
        "as_of": as_of,
    }


def last_year(closes: list[tuple[date, float]], years: int = 1) -> list[tuple[date, float]]:
    """The closes of the last `years` x 365 days up to the latest one (the 'one year' every figure is based on)."""
    if not closes:
        return closes
    cutoff = closes[-1][0] - timedelta(days=years * YEAR_DAYS)
    return [c for c in closes if c[0] > cutoff]


LIVE_MAX_AGE = timedelta(days=7)  # an older quote is ignored (the closes are as good)


def latest_view(info: StockInfo) -> dict | None:
    """Price, 1-year range and day-change base, using the stored latest quote when it is newer
    than the last daily close (NASDAQ publishes the close hours after the market shuts)."""
    if info.last_price is None or info.low is None or info.high is None:
        return None
    view = {
        "price": info.last_price,
        "prev_close": info.prev_close,
        "low": info.low,
        "high": info.high,
        "low_date": info.low_date,
        "high_date": info.high_date,
        "as_of": info.as_of,
        "live": False,
    }
    fresh = (
        info.live_price is not None
        and info.live_date is not None
        and info.live_at is not None
        and utcnow() - info.live_at < LIVE_MAX_AGE
        and (info.as_of is None or info.live_date >= info.as_of)
    )
    if not fresh:
        return view
    price = info.live_price
    view.update(price=price, as_of=info.live_date, live=True)
    if info.as_of is not None and info.live_date > info.as_of:
        view["prev_close"] = info.last_price  # the stored close is the previous session's
    if price < view["low"]:
        view["low"], view["low_date"] = price, info.live_date
    if price > view["high"]:
        view["high"], view["high_date"] = price, info.live_date
    return view


def with_latest(closes: list[tuple[date, float]], info: StockInfo | None) -> list[tuple[date, float]]:
    """The daily closes plus today's latest price as a last point, while the close isn't out yet."""
    view = latest_view(info) if info else None
    if view and view["live"] and closes and view["as_of"] > closes[-1][0]:
        return [*closes, (view["as_of"], view["price"])]
    return closes


def stats_from_info(info: StockInfo) -> dict | None:
    """The same figures, read from what was stored at the last refresh."""
    view = latest_view(info)
    if view is None:
        return None
    price, low, high, prev = view["price"], view["low"], view["high"], view["prev_close"]
    return {
        "price": price,
        "prev_close": prev,
        "change": price - prev if prev else 0.0,
        "change_pct": (price / prev - 1) * 100 if prev else 0.0,
        "low": low,
        "high": high,
        "low_date": view["low_date"],
        "high_date": view["high_date"],
        "position": position_in_range(price, low, high),
        "above_low_pct": (price / low - 1) * 100 if low else 0.0,
        "below_high_pct": (price / high - 1) * 100 if high else 0.0,
        "first_day": info.first_day,
        "days": info.n_days,
        "as_of": view["as_of"],
    }


def window_stats(closes: list[tuple[date, float]], info: StockInfo, years: int) -> dict | None:
    """Figures over the last `years` years from the stored closes (plus today's latest price).

    None when the prices don't reach back that far (a recent listing says little about a longer range).
    """
    closes = with_latest(closes, info)
    window = last_year(closes, years)
    if not window:
        return None
    start = window[-1][0] - timedelta(days=years * YEAR_DAYS)
    if window[0][0] > start + timedelta(days=10):  # slack: a window rarely starts on a trading day
        return None
    stats = compute_stats(window)
    price, low, high, prev = stats["price"], stats["low"], stats["high"], stats["prev_close"]
    return {
        "price": price,
        "prev_close": prev,
        "change": price - prev if prev else 0.0,
        "change_pct": (price / prev - 1) * 100 if prev else 0.0,
        "low": low,
        "high": high,
        "low_date": stats["low_date"],
        "high_date": stats["high_date"],
        "position": position_in_range(price, low, high),
        "above_low_pct": (price / low - 1) * 100 if low else 0.0,
        "below_high_pct": (price / high - 1) * 100 if high else 0.0,
        "first_day": stats["first_day"],
        "days": stats["n_days"],
        "as_of": stats["as_of"],
    }


def downsample(values: list[float], points: int = SPARK_POINTS) -> list[float]:
    """Evenly thin a series, always keeping the first and the last value."""
    if len(values) <= points:
        return values
    step = (len(values) - 1) / (points - 1)
    return [values[round(i * step)] for i in range(points)]


# ---- storing prices ----------------------------------------------------------------------

def remember_info(db: Session, symbol: str, facts: dict) -> StockInfo:
    """Create or update the company facts for a symbol (no prices)."""
    with write_lock:
        info = db.get(StockInfo, symbol) or StockInfo(symbol=symbol)
        db.add(info)
        info.name = facts.get("name") or info.name
        info.exchange = facts.get("exchange") or info.exchange
        info.is_nasdaq100 = bool(facts.get("is_nasdaq100", info.is_nasdaq100))
        db.commit()
        return info


def sectors_of(info: StockInfo) -> list[str]:
    return tags_for(info.symbol, info.sector, info.industry)


def store_prices(
    db: Session, symbol: str, rows: list[tuple[date, Decimal]], facts: dict | None = None, years: int = 1
) -> None:
    """Cache closes and work out the one-year figures from them.

    Only the days being written are replaced, so a one-year refresh never throws away the older
    history that a five-year refresh stored.
    """
    rows = sorted(rows)
    stats = compute_stats(last_year([(d, float(c)) for d, c in rows]))
    if stats is None:
        return
    with write_lock:
        for attempt in range(3):
            try:
                _write_prices(db, symbol, rows, facts, stats, years)
                return
            except OperationalError:  # e.g. a MySQL deadlock with a writer in another process
                db.rollback()
                if attempt == 2:
                    raise
                time.sleep(0.3 * (attempt + 1))


def _write_prices(
    db: Session, symbol: str, rows: list[tuple[date, Decimal]], facts: dict | None, stats: dict, years: int
) -> None:
    db.execute(delete(StockPrice).where(StockPrice.symbol == symbol, StockPrice.day >= rows[0][0]))
    db.add_all(StockPrice(symbol=symbol, day=d, close=c) for d, c in rows)
    info = db.get(StockInfo, symbol) or StockInfo(symbol=symbol)
    db.add(info)
    if facts:
        info.name = facts.get("name") or info.name
        info.exchange = facts.get("exchange") or info.exchange
        info.is_nasdaq100 = bool(facts.get("is_nasdaq100", info.is_nasdaq100))
    info.last_price = stats["price"]
    info.prev_close = stats["prev_close"]
    info.low, info.high = stats["low"], stats["high"]
    info.low_date, info.high_date = stats["low_date"], stats["high_date"]
    info.first_day, info.n_days, info.as_of = stats["first_day"], stats["n_days"], stats["as_of"]
    if facts:
        info.sector = facts.get("sector") or info.sector or ""
        info.industry = facts.get("industry") or info.industry or ""
    info.history_years = max(info.history_years or 1, years)
    info.updated_at = utcnow()
    db.commit()


def refresh_symbol(
    session_factory: sessionmaker, client: NasdaqClient, symbol: str, with_info: bool = False, years: int = 1
) -> bool:
    """Fetch and cache one stock. Returns False if NASDAQ had nothing usable."""
    try:
        rows = client.history(symbol, days=years * YEAR_DAYS + 15)
        facts = client.info(symbol) if with_info else None
    except MarketDataError as exc:
        log.warning("Could not refresh %s: %s", symbol, exc)
        fetch_status.price_failed(symbol, str(exc))
        return False
    if not rows:
        log.warning("No prices for %s", symbol)
        fetch_status.price_failed(symbol, "no prices found for it")
        return False
    profile = _profile_if_needed(session_factory, client, symbol)
    if profile:
        facts = {**(facts or {}), **profile}
    with session_factory() as db:
        store_prices(db, symbol, rows, facts, years)
    fetch_status.price_ok(symbol)
    return True


def _profile_if_needed(session_factory: sessionmaker, client: NasdaqClient, symbol: str) -> dict | None:
    """NASDAQ's sector/industry, fetched once, and only for stocks without a hand-made sector group."""
    if symbol.upper() in CURATED:
        return None
    with session_factory() as db:
        known = db.get(StockInfo, symbol)
        if known is not None and (known.industry or known.sector):
            return None
    try:
        return client.profile(symbol)
    except MarketDataError as exc:  # the prices matter more than the label
        log.warning("No sector for %s: %s", symbol, exc)
        return None


def is_stale(info: StockInfo | None, ttl: timedelta, years: int = 1) -> bool:
    """Old or missing prices, or fewer years of history than are needed."""
    return (
        info is None
        or info.updated_at is None
        or utcnow() - info.updated_at > ttl
        or (info.history_years or 1) < years
    )


# ---- background refreshing ---------------------------------------------------------------

class Refresher:
    """Fetches symbols on a few worker threads, never the same symbol twice at once."""

    def __init__(self, workers: int = 3):
        self._workers = workers
        self._pool: ThreadPoolExecutor | None = None
        self._lock = threading.Lock()
        self._pending: set[str] = set()
        self._failed: dict[str, float] = {}
        self.inline = False  # tests: do the work on the calling thread
        self.session_factory: sessionmaker = SessionLocal

    def enqueue(self, symbols: list[str], with_info: bool = False, years: int = 1) -> None:
        with self._lock:
            fresh = []
            for symbol in dict.fromkeys(symbols):
                recently_failed = time.monotonic() - self._failed.get(symbol, -RETRY_AFTER) < RETRY_AFTER
                if symbol in self._pending or recently_failed:
                    continue
                self._pending.add(symbol)
                fresh.append(symbol)
        for symbol in fresh:
            if self.inline:
                self._run(symbol, with_info, years)
            else:
                if self._pool is None:
                    self._pool = ThreadPoolExecutor(max_workers=self._workers, thread_name_prefix="stocks")
                self._pool.submit(self._run, symbol, with_info, years)

    def _run(self, symbol: str, with_info: bool, years: int) -> None:
        ok = False
        try:
            ok = refresh_symbol(self.session_factory, market_client(), symbol, with_info, years)
        except Exception:  # a background thread must never die quietly
            log.exception("Refreshing %s failed", symbol)
        finally:
            with self._lock:
                self._pending.discard(symbol)
                if ok:
                    self._failed.pop(symbol, None)
                else:
                    self._failed[symbol] = time.monotonic()

    def failed(self, symbols: list[str]) -> set[str]:
        """Symbols that couldn't be fetched recently."""
        with self._lock:
            return {
                s for s in symbols if time.monotonic() - self._failed.get(s, -RETRY_AFTER) < RETRY_AFTER
            }

    def forgive(self) -> None:
        """Let failed symbols be tried again right away (the user pressed refresh)."""
        with self._lock:
            self._failed.clear()

    def busy(self, symbols: list[str] | None = None) -> bool:
        with self._lock:
            return bool(self._pending) if symbols is None else bool(self._pending & set(symbols))

    def pending_count(self, symbols: list[str]) -> int:
        with self._lock:
            return len(self._pending & set(symbols))


refresher = Refresher()


# ---- the NASDAQ-100 universe -------------------------------------------------------------

def ensure_universe(db: Session) -> None:
    """Know which companies are in the NASDAQ-100 (checked once per server run)."""
    global _universe_checked
    have = db.scalar(select(func.count()).select_from(StockInfo).where(StockInfo.is_nasdaq100.is_(True)))
    if have and _universe_checked:
        return
    try:
        members = market_client().nasdaq100()
    except MarketDataError as exc:
        log.warning("Could not load the NASDAQ-100 list: %s", exc)
        fetch_status.list_failed("nasdaq100", str(exc))
        return
    if not members:
        fetch_status.list_failed("nasdaq100", "the market data service sent an empty company list")
        return
    with write_lock:
        for member in members:
            info = db.get(StockInfo, member["symbol"]) or StockInfo(symbol=member["symbol"])
            db.add(info)
            info.name = member["name"] or info.name
            info.exchange = info.exchange or "NASDAQ"
            info.market_cap = member["market_cap"] or info.market_cap
            info.is_nasdaq100 = True
        db.execute(
            update(StockInfo)
            .where(StockInfo.is_nasdaq100.is_(True), StockInfo.symbol.notin_([m["symbol"] for m in members]))
            .values(is_nasdaq100=False)
        )
        db.commit()
    _universe_checked = True
    fetch_status.list_ok("nasdaq100")


def ensure_broad_universe(db: Session) -> None:
    """Know every NASDAQ company worth $1B or more, from NASDAQ's screener (checked once per server run).

    Followed stocks and the NASDAQ-100 keep working if the screener is down; the page just shows
    what is already stored.
    """
    global _broad_checked
    have = db.scalar(select(func.count()).select_from(StockInfo).where(StockInfo.is_broad.is_(True)))
    if have and _broad_checked:
        return
    try:
        members = market_client().screener(BROAD_MIN_CAP)
    except MarketDataError as exc:
        log.warning("Could not load the NASDAQ $1B+ list: %s", exc)
        fetch_status.list_failed("nasdaq1b", str(exc))
        return
    if not members:
        fetch_status.list_failed("nasdaq1b", "the market data service sent an empty company list")
        return
    with write_lock:
        for member in members:
            info = db.get(StockInfo, member["symbol"]) or StockInfo(symbol=member["symbol"])
            db.add(info)
            info.name = info.name or member["name"]
            info.exchange = info.exchange or "NASDAQ"
            info.market_cap = member["market_cap"] or info.market_cap
            info.is_broad = True
            if not (info.sector or info.industry) and member["symbol"] not in CURATED:
                info.sector, info.industry = member["sector"], member["industry"]
        db.execute(
            update(StockInfo)
            .where(StockInfo.is_broad.is_(True), StockInfo.symbol.notin_([m["symbol"] for m in members]))
            .values(is_broad=False)
        )
        db.commit()
    _broad_checked = True
    fetch_status.list_ok("nasdaq1b")


def universe_column(universe: str):
    """The StockInfo flag that marks membership of a ranking universe."""
    return StockInfo.is_broad if universe == "nasdaq1b" else StockInfo.is_nasdaq100


class UniverseLoader:
    """Loads a company list (NASDAQ-100 or $1B+) without making a page request wait for NASDAQ.

    NASDAQ can be slow or refuse us; a page must still open from what is already stored.
    Attempts are spaced out so a failing NASDAQ is not hammered on every request.
    """

    RETRY_EVERY = 600  # seconds between attempts while the list couldn't be loaded

    def __init__(self, load=None, checked=None) -> None:
        self._load = load or (lambda db: ensure_universe(db))
        self._checked = checked or (lambda: _universe_checked)
        self._lock = threading.Lock()
        self._running = False
        self._last_try = float("-inf")
        self.inline = False  # tests: do the work on the calling thread
        self.session_factory: sessionmaker = SessionLocal

    def request(self) -> None:
        if self._checked():
            return
        with self._lock:
            if self._running or time.monotonic() - self._last_try < self.RETRY_EVERY:
                return
            self._running = True
            self._last_try = time.monotonic()
        if self.inline:
            self._run()
        else:
            threading.Thread(target=self._run, name="universe", daemon=True).start()

    def _run(self) -> None:
        try:
            with self.session_factory() as db:
                self._load(db)
        except Exception:
            log.exception("Loading the company list failed")
        finally:
            with self._lock:
                self._running = False

    def busy(self) -> bool:
        with self._lock:
            return self._running

    def retry_in(self) -> int:
        """Seconds until the next automatic attempt (0 when one can start now)."""
        with self._lock:
            return max(0, int(self.RETRY_EVERY - (time.monotonic() - self._last_try)))

    def retry_now(self) -> None:
        """Forget the waiting time and try again at once (the user pressed Retry)."""
        with self._lock:
            self._last_try = float("-inf")
        self.request()


universe_loader = UniverseLoader()
broad_loader = UniverseLoader(lambda db: ensure_broad_universe(db), lambda: _broad_checked)


def loader_for(universe: str) -> UniverseLoader:
    return broad_loader if universe == "nasdaq1b" else universe_loader


def universe_progress(db: Session, years: int = 1, universe: str = "nasdaq100") -> tuple[int, int]:
    """(companies with prices for `years` years, companies in the universe)."""
    rows = db.scalars(select(StockInfo).where(universe_column(universe).is_(True))).all()
    return sum(1 for r in rows if r.updated_at is not None and (r.history_years or 1) >= years), len(rows)


def clear_failures(universe: str) -> None:
    """Forget the recorded failures (Retry): they are tried again and re-recorded if they still fail."""
    with write_lock, refresher.session_factory() as db:
        db.execute(
            update(StockInfo)
            .where(universe_column(universe).is_(True), StockInfo.fetch_failed_at.is_not(None))
            .values(fetch_failed_at=None, fetch_error="")
        )
        db.commit()


def download_progress(db: Session, years: int, universe: str, loaded: int, total: int) -> dict:
    """Where the downloading stands, in words the page can show as it is.

    stage: "list" (getting the company list), "prices" (downloading), "stalled" (nothing is
    running and some companies failed), "done".
    """
    loader = loader_for(universe)
    rows = db.scalars(select(StockInfo).where(universe_column(universe).is_(True))).all()
    members = [r.symbol for r in rows]
    pending = refresher.pending_count(members)
    cutoff = utcnow() - timedelta(seconds=RETRY_AFTER)
    recent = [r for r in rows if r.fetch_failed_at is not None and r.fetch_failed_at > cutoff]
    failed = len(recent)
    error = max(recent, key=lambda r: r.fetch_failed_at).fetch_error if recent else None
    source = getattr(market_client(), "last_used", None)
    out = {"stage": "done", "message": "", "detail": None, "pending": pending, "failed": failed,
           "source": source, "retry_in": 0}
    if total == 0:
        list_error = fetch_status.list_error(db, universe)
        out["stage"] = "list"
        if loader.busy():
            out["message"] = "Connecting to the market data service and fetching the company list…"
        elif list_error:
            out["message"] = "Couldn't get the company list. The market data service didn't answer."
            out["detail"] = list_error
            out["retry_in"] = loader.retry_in()
        else:
            out["message"] = "Waiting to fetch the company list…"
    elif loaded < total:
        if pending:
            out["stage"] = "prices"
            out["message"] = f"Downloading prices… {loaded} of {total} companies"
            if failed:
                out["detail"] = f"{failed} couldn't be fetched so far" + (f": {error}" if error else "")
        elif failed:
            out["stage"] = "stalled"
            out["message"] = f"{failed} of {total - loaded} missing companies couldn't be fetched."
            out["detail"] = error or "the market data service refused or didn't answer"
        else:
            out["stage"] = "prices"
            out["message"] = f"Queuing downloads… {loaded} of {total} companies"
    return out


def near_low_ranking(
    db: Session,
    min_market_cap: float | None,
    sectors: list[str],
    page: int,
    page_size: int,
    years: int = 1,
    universe: str = "nasdaq100",
    max_market_cap: float | None = None,
) -> tuple[list[StockInfo], int, dict[str, int]]:
    """One page of the NASDAQ-100 (or all NASDAQ companies worth $1B+), closest to the `years`-year low first.

    Also returns how many companies match the filters, and how many companies are in each sector
    group (counted before the sector filter, so you can see what ticking another group would add).
    """
    rows = db.scalars(select(StockInfo).where(universe_column(universe).is_(True))).all()
    big_enough = [
        r
        for r in rows
        if (min_market_cap is None or (r.market_cap or 0) >= min_market_cap)
        and (max_market_cap is None or (r.market_cap or 0) <= max_market_cap)
    ]
    if years == 1:
        eligible = [r for r in big_enough if r.low is not None and r.n_days >= MIN_DAYS_FOR_RANKING]

        def position(r: StockInfo) -> float:
            v = latest_view(r)
            return position_in_range(v["price"], v["low"], v["high"])

    else:
        # Longer windows come from the stored closes; companies not yet loaded that far back wait.
        ready = [r for r in big_enough if r.low is not None and (r.history_years or 1) >= years]
        series = closes_for(db, [r.symbol for r in ready])
        windowed = {r.symbol: window_stats(series[r.symbol], r, years) for r in ready}
        eligible = [r for r in ready if windowed[r.symbol] is not None]

        def position(r: StockInfo) -> float:
            return windowed[r.symbol]["position"]

    eligible.sort(key=lambda r: (position(r), r.symbol))
    # One company can list several share classes (Alphabet: GOOG and GOOGL): show it once.
    seen: set[str] = set()
    unique = []
    for row in eligible:
        key = row.name.strip().lower()
        if key and key in seen:
            continue
        seen.add(key)
        unique.append(row)

    counts = {theme: 0 for theme in THEMES}
    for row in unique:
        for tag in sectors_of(row):
            counts[tag] += 1
    if sectors:  # a company matches if it is in ANY of the chosen groups
        wanted = set(sectors)
        unique = [r for r in unique if wanted & set(sectors_of(r))]
    start = (page - 1) * page_size
    return unique[start : start + page_size], len(unique), counts


def closes_for(db: Session, symbols: list[str]) -> dict[str, list[tuple[date, float]]]:
    series: dict[str, list[tuple[date, float]]] = {s: [] for s in symbols}
    if not symbols:
        return series
    rows = db.execute(
        select(StockPrice.symbol, StockPrice.day, StockPrice.close)
        .where(StockPrice.symbol.in_(symbols))
        .order_by(StockPrice.symbol, StockPrice.day)
    )
    for symbol, day, close in rows:
        series[symbol].append((day, float(close)))
    return series


# ---- latest prices: one poller for everybody ---------------------------------------------

def refresh_quotes(session_factory: sessionmaker, client: NasdaqClient) -> int:
    """Fetch the latest price of the NASDAQ-100 (one request) and of every followed stock outside
    it, and store them. Users only ever read the stored values. Returns how many were stored."""
    quotes: dict[str, tuple[float, date | None]] = {}
    listed = True
    try:
        quotes.update(client.nasdaq100_quotes())
    except MarketDataError as exc:
        listed = False
        log.warning("Could not fetch NASDAQ-100 prices in one request: %s", exc)
    with session_factory() as db:
        wanted = set(db.scalars(select(WatchItem.symbol).distinct()))
        if not listed:  # no one-request list from any source: ask for each company
            wanted |= set(db.scalars(select(StockInfo.symbol).where(StockInfo.is_nasdaq100.is_(True))))
    for symbol in sorted(wanted - quotes.keys()):
        try:
            quote = client.quote(symbol)
        except MarketDataError as exc:
            log.warning("Could not fetch the price of %s: %s", symbol, exc)
            continue
        if quote:
            quotes[symbol] = quote
    if not quotes:
        return 0
    now = utcnow()
    stored = 0
    with write_lock, session_factory() as db:
        for info in db.scalars(select(StockInfo).where(StockInfo.symbol.in_(list(quotes)))):
            price, day = quotes[info.symbol]
            info.live_price, info.live_date, info.live_at = price, day, now
            stored += 1
        db.commit()
    return stored


def market_is_open(now: datetime | None = None) -> bool:
    """Weekdays 04:00-20:00 New York time (pre-market through after-hours)."""
    et = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    return et.weekday() < 5 and 4 <= et.hour < 20


class QuotePoller:
    """A single background thread, started with the server, that keeps the latest prices fresh."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, interval: int, session_factory: sessionmaker = SessionLocal) -> None:
        if interval <= 0 or self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, args=(interval, session_factory), name="quotes", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _loop(self, interval: int, session_factory: sessionmaker) -> None:
        first = True
        while True:
            # Outside trading hours nothing moves: one fetch at start-up, then check hourly.
            if first or market_is_open():
                try:
                    with session_factory() as db:
                        ensure_universe(db)  # so there are rows to price on a fresh database
                    refresh_quotes(session_factory, market_client())
                except Exception:  # the loop must outlive any one failure
                    log.exception("Quote refresh failed")
                first = False
            if self._stop.wait(interval if market_is_open() else max(interval, 3600)):
                return


quote_poller = QuotePoller()


# ---- the daily price run, with catch-up -------------------------------------------------

DAILY_JOB = "daily_prices"
CLOSE_PUBLISHED = clock_time(16, 30)  # New York; NASDAQ publishes the day's close shortly after 16:00
NY = ZoneInfo("America/New_York")


def last_close_published(now: datetime | None = None) -> datetime:
    """The most recent moment (UTC, naive) at which a market day's close became available."""
    et = (now or datetime.now(timezone.utc)).astimezone(NY)
    day = et.date()
    if et.time() < CLOSE_PUBLISHED:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    moment = datetime.combine(day, CLOSE_PUBLISHED, tzinfo=NY)
    return moment.astimezone(timezone.utc).replace(tzinfo=None)


def daily_run_due(session_factory: sessionmaker, now: datetime | None = None) -> bool:
    """True if no successful run happened since the last close was published."""
    with session_factory() as db:
        job = db.get(JobRun, DAILY_JOB)
    if job is None or job.last_success_at is None:
        return True
    return job.last_success_at < last_close_published(now)


def _record_run(session_factory: sessionmaker, started: datetime, ok: bool, status: str) -> None:
    with write_lock, session_factory() as db:
        job = db.get(JobRun, DAILY_JOB) or JobRun(name=DAILY_JOB)
        db.add(job)
        job.last_attempt_at = started
        if ok:
            job.last_success_at = utcnow()
        job.last_status = status[:300]
        db.commit()


def run_daily_prices(session_factory: sessionmaker, client: NasdaqClient) -> bool:
    """Refresh the closes of the NASDAQ-100 and every followed stock, then record the outcome.

    A run only counts as successful when every symbol was fetched; otherwise it stays due and
    the hourly check tries again. One fetch brings in all days since the last one, so a run
    after a missed day fills the gap by itself.
    """
    started = utcnow()
    failed: list[str] = []
    try:
        with session_factory() as db:
            ensure_universe(db)
            ensure_broad_universe(db)
            universe = set(
                db.scalars(select(StockInfo.symbol).where(StockInfo.is_nasdaq100.is_(True) | StockInfo.is_broad.is_(True)))
            )
            followed = set(db.scalars(select(WatchItem.symbol).distinct()))
        symbols = sorted(universe | followed)
        if not symbols:
            _record_run(session_factory, started, False, "no stocks to refresh")
            return False
        for symbol in symbols:
            years = LONG_YEARS  # the NASDAQ-100 keeps five years too, for the longer ranking ranges
            try:
                ok = refresh_symbol(session_factory, client, symbol, years=years)
            except Exception:  # one bad symbol must not stop the rest
                log.exception("Daily refresh of %s failed", symbol)
                ok = False
            if not ok:
                failed.append(symbol)
    except Exception as exc:
        log.exception("Daily price run failed")
        _record_run(session_factory, started, False, f"error: {exc}")
        return False
    if failed:
        _record_run(session_factory, started, False, f"{len(failed)} of {len(symbols)} failed: {', '.join(failed[:10])}")
        return False
    _record_run(session_factory, started, True, f"refreshed {len(symbols)} stocks")
    return True


class DailyPriceJob:
    """Checks every hour (and at start-up) whether the daily run is due, and runs it if so.

    So a day missed because the server was off is made up as soon as it is back on.
    """

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, check_every: int = 3600, session_factory: sessionmaker = SessionLocal) -> None:
        if check_every <= 0 or self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, args=(check_every, session_factory), name="daily-prices", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _loop(self, check_every: int, session_factory: sessionmaker) -> None:
        while True:
            try:
                if daily_run_due(session_factory):
                    run_daily_prices(session_factory, market_client())
            except Exception:
                log.exception("Daily price check failed")
            if self._stop.wait(check_every):
                return


daily_job = DailyPriceJob()
