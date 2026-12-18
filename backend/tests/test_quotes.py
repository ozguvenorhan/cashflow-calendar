"""Latest prices: fetched once by a background job and stored, so no user request hits NASDAQ."""

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app import stocks_service as svc
from app.marketdata import MarketDataError, parse_quote, parse_quote_date, parse_quote_list
from app.models import JobRun, StockInfo, WatchItem

from .test_stocks import LAST_DAY, env, fact, get_watch, item, history  # noqa: F401  (env is a fixture)

MONDAY = date(2026, 12, 14)  # the market day after LAST_DAY (Friday)


def test_parse_quote_date():
    assert parse_quote_date("Dec 14, 2026 4:20 PM ET") == MONDAY
    assert parse_quote_date("Closed at Dec 14, 2026 4:00 PM ET") == MONDAY
    assert parse_quote_date("Dec 14, 2026") == MONDAY
    assert parse_quote_date("") is None and parse_quote_date("N/A") is None


def test_parse_quote_list_and_single_quote():
    listing = {"data": {"date": "Dec 14, 2026", "data": {"rows": [
        {"symbol": "nvda", "lastSalePrice": "$124.3742"},
        {"symbol": "BAD", "lastSalePrice": "N/A"},
    ]}}}
    assert parse_quote_list(listing) == {"NVDA": (124.3742, MONDAY)}
    single = {"data": {"primaryData": {"lastSalePrice": "$124.38", "lastTradeTimestamp": "Dec 14, 2026 4:20 PM ET"}}}
    assert parse_quote(single) == (124.38, MONDAY)
    assert parse_quote({"data": None}) is None


class QuoteMarket:
    def __init__(self, listing=None, single=None):
        self.listing, self.single, self.calls = listing or {}, single or {}, []

    def nasdaq100_quotes(self):
        self.calls.append("list")
        return self.listing

    def quote(self, symbol):
        self.calls.append(symbol)
        if symbol == "BROKEN":
            raise MarketDataError("boom")
        return self.single.get(symbol)


def test_poller_stores_one_price_for_everybody_and_users_never_fetch(env):
    client, market, factory = env
    get_watch(client)  # user-a follows ANT and NVDA (closes up to Friday)
    get_watch(client, "user-b")
    nvda_close = item(client, "NVDA")["stats"]["price"]

    quotes = QuoteMarket(listing={"NVDA": (100.0, MONDAY)}, single={"ANT": (130.0, MONDAY)})
    assert svc.refresh_quotes(factory, quotes) == 2
    # one list request + one request for the only followed stock outside the NASDAQ-100
    assert quotes.calls == ["list", "ANT"]

    for user in ("user-a", "user-b"):  # both read the same stored value, no new requests
        stats = item(client, "NVDA", user)["stats"]
        assert stats["price"] == 100.0 and stats["as_of"] == str(MONDAY)
        # the change is against the last stored close, because Monday's close isn't published yet
        assert stats["prev_close"] == nvda_close
        assert stats["change"] == 100.0 - nvda_close
    assert quotes.calls == ["list", "ANT"]
    # the chart gets today's price as its last point
    assert item(client, "NVDA")["history"][-1] == [str(MONDAY), 100.0]


def test_a_new_low_moves_the_range_and_ranking(env):
    client, market, factory = env
    get_watch(client)
    low = item(client, "NVDA")["stats"]["low"]
    svc.refresh_quotes(factory, QuoteMarket(listing={"NVDA": (low - 5, MONDAY)}))
    stats = item(client, "NVDA")["stats"]
    assert stats["low"] == low - 5 and stats["low_date"] == str(MONDAY) and stats["position"] == 0


def test_once_the_close_is_published_the_day_change_uses_it(env):
    client, market, factory = env
    get_watch(client)
    with factory() as db:
        info = db.get(StockInfo, "NVDA")
        prev = info.prev_close
    # a quote dated the same day as the last close: price is newer, change base stays prev_close
    svc.refresh_quotes(factory, QuoteMarket(listing={"NVDA": (info.last_price + 1, LAST_DAY)}))
    stats = item(client, "NVDA")["stats"]
    assert stats["price"] == info.last_price + 1 and stats["prev_close"] == prev


def test_old_quotes_are_ignored(env):
    client, market, factory = env
    get_watch(client)
    svc.refresh_quotes(factory, QuoteMarket(listing={"NVDA": (1.0, MONDAY)}))
    with factory() as db:
        info = db.get(StockInfo, "NVDA")
        info.live_at = datetime(2026, 11, 1)
        db.commit()
    assert item(client, "NVDA")["stats"]["price"] != 1.0


def test_a_failing_symbol_does_not_stop_the_others(env):
    client, market, factory = env
    get_watch(client)
    with factory() as db:
        db.add(WatchItem(user_id="user-a", symbol="BROKEN", name="x"))
        db.commit()
    assert svc.refresh_quotes(factory, QuoteMarket(listing={"NVDA": (99.0, MONDAY)})) == 1


def test_market_hours():
    ny = lambda y, m, d, h: datetime(y, m, d, tzinfo=timezone.utc) + timedelta(hours=h + 5)  # December: New York = UTC-5
    assert svc.market_is_open(ny(2026, 12, 14, 10))       # Monday morning
    assert not svc.market_is_open(ny(2026, 12, 14, 22))   # Monday night
    assert not svc.market_is_open(ny(2026, 12, 12, 10))   # Saturday


# ---- the daily run and its catch-up ------------------------------------------------------

def ny(y, m, d, h, minute=0):  # December: New York = UTC-5
    return datetime(y, m, d, h + 5, minute, tzinfo=timezone.utc)


def test_last_close_published_skips_weekends_and_waits_for_the_close():
    friday = datetime(2026, 12, 11, 21, 30)  # 16:30 New York, in UTC (naive)
    assert svc.last_close_published(ny(2026, 12, 12, 10)) == friday            # Saturday
    assert svc.last_close_published(ny(2026, 12, 14, 9)) == friday             # Monday before the close
    assert svc.last_close_published(ny(2026, 12, 14, 17)) == datetime(2026, 12, 14, 21, 30)


def test_a_missed_day_is_caught_up_and_recorded(env):
    client, market, factory = env
    get_watch(client)
    assert svc.daily_run_due(factory)  # never ran

    assert svc.run_daily_prices(factory, market)
    assert not svc.daily_run_due(factory)
    with factory() as db:
        job = db.get(JobRun, svc.DAILY_JOB)
        assert job.last_success_at is not None and "refreshed" in job.last_status

    # the server stays off past the next close: the run is due again
    assert svc.daily_run_due(factory, now=svc.utcnow().replace(tzinfo=timezone.utc) + timedelta(days=3))


def test_a_run_with_failures_stays_due(env):
    client, market, factory = env
    get_watch(client)
    with factory() as db:
        db.add(WatchItem(user_id="user-a", symbol="NOPE", name="x"))
        db.commit()
    assert not svc.run_daily_prices(factory, market)  # no prices for NOPE
    assert svc.daily_run_due(factory)
    with factory() as db:
        job = db.get(JobRun, svc.DAILY_JOB)
        assert job.last_success_at is None and job.last_attempt_at is not None and "NOPE" in job.last_status
