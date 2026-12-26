import threading
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import stocks_service as svc
from app.auth import CurrentUser, current_user
from app.database import Base, get_db
from app.main import app
from app.marketdata import (
    MarketDataError,
    clean_company_name,
    parse_history,
    parse_info,
    parse_money,
    parse_nasdaq100,
    parse_profile,
    parse_search,
)
from app.models import Holding, StockInfo, StockPrice, User, WatchItem

LAST_DAY = date(2026, 12, 11)


# ---- parsing NASDAQ's JSON ---------------------------------------------------------------

def test_parse_money():
    assert parse_money("$1,234.50") == Decimal("1234.50")
    assert parse_money("$127.53") == Decimal("127.53")
    assert parse_money("N/A") is None and parse_money("") is None and parse_money(None) is None
    assert parse_money("abc") is None


def test_clean_company_name():
    assert clean_company_name("NVIDIA Corporation Common Stock") == "NVIDIA Corporation"
    assert clean_company_name("Anthropic, PBC Class A Common Stock") == "Anthropic, PBC"
    assert clean_company_name("Coca-Cola Europacific Partners PLC Ordinary Shares") == "Coca-Cola Europacific Partners PLC"
    assert clean_company_name("Apple Inc.") == "Apple Inc."


def test_parse_history_sorts_oldest_first_and_skips_bad_rows():
    payload = {"data": {"tradesTable": {"rows": [
        {"date": "12/11/2026", "close": "$127.53"},
        {"date": "12/10/2026", "close": "$125.69"},
        {"date": "garbage", "close": "$1.00"},
        {"date": "12/09/2026", "close": "N/A"},
        {"date": "12/08/2026", "close": "$0.00"},
    ]}}}
    assert parse_history(payload) == [(date(2026, 12, 10), Decimal("125.69")), (date(2026, 12, 11), Decimal("127.53"))]
    assert parse_history({"data": None}) == []


def test_parse_info_recognises_nasdaq_other_exchanges_and_unknown_symbols():
    ant = parse_info({"data": {"symbol": "ANT", "companyName": "Anthropic, PBC Class A Common Stock",
                               "exchange": "NASDAQ-GS", "isNasdaqListed": True, "isNasdaq100": False}, "status": {"rCode": 200}})
    assert ant == {"symbol": "ANT", "name": "Anthropic, PBC", "exchange": "NASDAQ-GS", "is_nasdaq": True, "is_nasdaq100": False}
    ibm = parse_info({"data": {"symbol": "IBM", "companyName": "International Business Machines Corporation Common Stock",
                               "exchange": "NYSE", "isNasdaqListed": False}, "status": {"rCode": 200}})
    assert ibm["is_nasdaq"] is False
    assert parse_info({"data": None, "status": {"rCode": 400}}) is None


def test_parse_profile():
    payload = {"data": {"Sector": {"value": "Technology"}, "Industry": {"value": "Semiconductors"}}}
    assert parse_profile(payload) == {"sector": "Technology", "industry": "Semiconductors"}
    assert parse_profile({"data": {"Sector": {"value": None}, "Industry": {"value": None}}}) is None
    assert parse_profile({"data": None}) is None


def test_parse_nasdaq100_and_search():
    members = parse_nasdaq100({"data": {"data": {"rows": [
        {"symbol": "aapl", "companyName": "Apple Inc. Common Stock", "marketCap": "4,918,416,997,900"},
        {"symbol": "", "companyName": "nope"},
        {"symbol": "XYZ", "companyName": "X Corp", "marketCap": "N/A"},
    ]}}})
    assert members == [{"symbol": "AAPL", "name": "Apple Inc.", "market_cap": 4_918_416_997_900.0},
                       {"symbol": "XYZ", "name": "X Corp", "market_cap": None}]
    hits = parse_search({"data": [
        {"symbol": "NVDA", "name": "NVIDIA Corporation Common Stock", "asset": "STOCKS", "exchange": "NASDAQ-GS", "subCategory": "Common Stock"},
        {"symbol": "AIQD", "name": "Some ETN", "asset": "ETF", "exchange": "NASDAQ-GM"},
        {"symbol": "APLE", "name": "Apple Hospitality REIT, Inc. Common Shares", "asset": "STOCKS", "exchange": "NYSE", "subCategory": "Common Shares"},
        {"symbol": "HOLOW", "name": "MicroCloud Hologram Inc.", "asset": "STOCKS", "exchange": "NASDAQ-CM", "subCategory": "Warrant"},
    ]})
    assert hits == [{"symbol": "NVDA", "name": "NVIDIA Corporation"}]


# ---- the numbers -------------------------------------------------------------------------

def day(n: int) -> date:
    return LAST_DAY - timedelta(days=n)


def test_position_matches_the_example_from_the_brief():
    # low 50, high 70, now 52 -> 2 / (70 - 50) = 10% of the way up the range
    assert svc.position_in_range(52, 50, 70) == pytest.approx(0.10)
    assert svc.position_in_range(50, 50, 70) == 0 and svc.position_in_range(70, 50, 70) == 1
    assert svc.position_in_range(5, 5, 5) == 0  # flat range does not divide by zero


def test_compute_stats():
    closes = [(day(4), 60.0), (day(3), 70.0), (day(2), 50.0), (day(1), 55.0), (day(0), 52.0)]
    s = svc.compute_stats(closes)
    assert (s["price"], s["prev_close"], s["low"], s["high"]) == (52.0, 55.0, 50.0, 70.0)
    assert (s["low_date"], s["high_date"], s["as_of"], s["first_day"], s["n_days"]) == (day(2), day(3), day(0), day(4), 5)
    assert svc.compute_stats([]) is None
    assert svc.compute_stats([(day(0), 9.0)])["prev_close"] is None  # a brand-new listing has no previous close


def test_downsample_keeps_the_ends():
    values = [float(i) for i in range(250)]
    thin = svc.downsample(values, 64)
    assert len(thin) == 64 and thin[0] == 0.0 and thin[-1] == 249.0
    assert svc.downsample([1.0, 2.0], 64) == [1.0, 2.0]


# ---- API: fake market, in-memory database ------------------------------------------------

def history(low: float, high: float, now: float, n: int = 250) -> list[tuple[date, Decimal]]:
    """n daily closes ending on LAST_DAY: starts at the high, falls to the low, then climbs to `now`."""
    down, up = n * 2 // 5, n - n * 2 // 5
    prices = [high + (low - high) * i / (down - 1) for i in range(down)]
    prices += [low + (now - low) * (i + 1) / up for i in range(up)]
    prices[-1] = now
    return [(LAST_DAY - timedelta(days=n - 1 - i), Decimal(str(round(p, 4)))) for i, p in enumerate(prices)]


class FakeMarket:
    def __init__(self):
        self.histories: dict[str, list] = {}
        self.facts: dict[str, dict] = {}
        self.universe: list[dict] = []
        self.broad: list[dict] = []
        self.broken: set[str] = set()
        self.hits: list[dict] = []
        self.history_calls: list[tuple[str, int | None]] = []
        self.profiles: dict[str, dict] = {}
        self.profile_calls: list[str] = []

    def info(self, symbol):
        return self.facts.get(symbol)

    def history(self, symbol, days=None):
        self.history_calls.append((symbol, days))
        if symbol in self.broken:
            raise MarketDataError("boom")
        rows = self.histories.get(symbol, [])
        if days is not None:  # like the real service: only the days asked for
            rows = [r for r in rows if r[0] >= LAST_DAY - timedelta(days=days)]
        return rows

    def profile(self, symbol):
        self.profile_calls.append(symbol)
        return self.profiles.get(symbol)

    def nasdaq100(self):
        return self.universe

    def screener(self, min_market_cap=0):
        return [m for m in self.broad if m["market_cap"] >= min_market_cap]

    def search(self, query):
        return self.hits


def fact(symbol, name, nasdaq=True, ndx=False):
    return {"symbol": symbol, "name": name, "exchange": "NASDAQ-GS" if nasdaq else "NYSE", "is_nasdaq": nasdaq, "is_nasdaq100": ndx}


@pytest.fixture()
def env(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    def fake_user(request: Request, db=Depends(get_db)):
        uid = request.headers.get("X-Test-User", "user-a")
        if db.get(User, uid) is None:
            db.add(User(id=uid, name=uid))
            db.commit()
        return CurrentUser(uid, uid)

    market = FakeMarket()
    market.facts = {"ANT": fact("ANT", "Anthropic, PBC"), "NVDA": fact("NVDA", "NVIDIA Corporation", ndx=True),
                    "IBM": fact("IBM", "International Business Machines Corporation", nasdaq=False)}
    market.histories = {"ANT": history(73.85, 128.27, 121.64, n=16), "NVDA": history(120, 190, 127.53)}

    refresher = svc.Refresher()
    refresher.inline = True
    refresher.session_factory = factory
    monkeypatch.setattr(svc, "refresher", refresher)
    loader = svc.UniverseLoader()
    loader.inline = True
    loader.session_factory = factory
    monkeypatch.setattr(svc, "universe_loader", loader)
    monkeypatch.setattr(svc, "_universe_checked", False)
    broad = svc.UniverseLoader(lambda db: svc.ensure_broad_universe(db), lambda: svc._broad_checked)
    broad.inline = True
    broad.session_factory = factory
    monkeypatch.setattr(svc, "broad_loader", broad)
    monkeypatch.setattr(svc, "_broad_checked", False)
    svc._search_cache.clear()
    svc.set_market_client(market)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[current_user] = fake_user
    yield TestClient(app), market, factory
    app.dependency_overrides.clear()
    svc.set_market_client(None)


def get_watch(client, user="user-a"):
    return client.get("/api/stocks/watchlist", headers={"X-Test-User": user}).json()


def item(client, symbol, user="user-a"):
    return next(i for i in get_watch(client, user)["items"] if i["symbol"] == symbol)


def test_new_users_start_by_following_anthropic_and_nvidia(env):
    client, _, _ = env
    data = get_watch(client)
    assert [(i["symbol"], i["name"]) for i in data["items"]] == [("ANT", "Anthropic"), ("NVDA", "NVIDIA")]
    assert all(i["status"] == "ready" for i in data["items"]) and not data["loading"]
    ant = data["items"][0]
    assert ant["stats"]["days"] == 16 and ant["stats"]["price"] == 121.64  # only 16 trading days since the IPO
    assert len(ant["history"]) == 16 and ant["history"][-1] == [str(LAST_DAY), 121.64]
    assert ant["holdings"] == [] and ant["shares"] == 0 and ant["value"] == 0


def test_the_starter_stocks_are_added_once(env):
    client, _, _ = env
    first = get_watch(client)["items"]
    assert client.delete(f"/api/stocks/watchlist/{first[0]['id']}").status_code == 204
    assert [i["symbol"] for i in get_watch(client)["items"]] == ["NVDA"]  # removing Anthropic sticks


def test_range_numbers_for_a_followed_stock(env):
    client, market, _ = env
    market.histories["NVDA"] = history(50, 70, 52)  # the example from the brief
    nvda = item(client, "NVDA")["stats"]
    assert (nvda["low"], nvda["high"], nvda["price"]) == (50.0, 70.0, 52.0)
    assert nvda["position"] == pytest.approx(0.10, abs=1e-6)
    assert nvda["above_low_pct"] == pytest.approx(4.0, abs=1e-6)
    assert nvda["below_high_pct"] == pytest.approx((52 / 70 - 1) * 100, abs=1e-6)


# ---- holdings: several purchases, money put in, profit -----------------------------------

def add_holding(client, item_id, shares, invested=None, user="user-a"):
    body = {"shares": str(shares)}
    if invested is not None:
        body["invested"] = str(invested)
    return client.post(f"/api/stocks/watchlist/{item_id}/holdings", json=body, headers={"X-Test-User": user})


def test_each_purchase_is_its_own_row_and_profit_is_worked_out(env):
    client, _, _ = env
    nvda = item(client, "NVDA")  # price 127.53
    r = add_holding(client, nvda["id"], 10, 1000)
    assert r.status_code == 201
    row = r.json()["holdings"][0]
    assert (row["shares"], row["invested"]) == (10, 1000)
    assert row["value"] == pytest.approx(1275.30) and row["profit"] == pytest.approx(275.30) and row["profit_pct"] == pytest.approx(27.53)

    r = add_holding(client, nvda["id"], 5.5, 800)  # a second purchase, at a higher price
    card = r.json()
    assert [h["shares"] for h in card["holdings"]] == [10, 5.5]
    assert card["shares"] == 15.5 and card["value"] == pytest.approx(1976.72)
    assert card["invested"] == 1800 and card["profit"] == pytest.approx(176.72)
    assert card["profit_pct"] == pytest.approx(176.72 / 1800 * 100, abs=0.01)
    assert card["holdings_without_cost"] == 0


def test_holdings_without_a_cost_count_toward_value_but_not_profit(env):
    client, _, _ = env
    nvda = item(client, "NVDA")
    add_holding(client, nvda["id"], 10, 1000)
    card = add_holding(client, nvda["id"], 4).json()  # amount paid not known
    assert card["shares"] == 14 and card["value"] == pytest.approx(1785.42)  # value includes all 14 shares
    assert card["invested"] == 1000 and card["profit"] == pytest.approx(275.30)  # profit only the 10 with a cost
    assert card["holdings_without_cost"] == 1
    assert card["holdings"][1]["invested"] is None and card["holdings"][1]["profit"] is None


def test_totals_add_up_across_stocks(env):
    client, _, _ = env
    add_holding(client, item(client, "NVDA")["id"], 10, 1000)   # worth 1275.30, profit +275.30
    add_holding(client, item(client, "ANT")["id"], 20, 2600)    # worth 2432.80, profit -167.20
    data = get_watch(client)
    assert data["total_value"] == pytest.approx(3708.10)
    assert data["total_invested"] == 3600
    assert data["total_profit"] == pytest.approx(108.10) and data["total_profit_pct"] == pytest.approx(3.0, abs=0.01)


def test_no_money_put_in_means_no_profit_figure(env):
    client, _, _ = env
    add_holding(client, item(client, "NVDA")["id"], 3)
    data = get_watch(client)
    assert data["total_value"] == pytest.approx(382.59)
    assert data["total_invested"] is None and data["total_profit"] is None and data["total_profit_pct"] is None


def test_editing_and_removing_a_purchase(env):
    client, _, _ = env
    nvda = item(client, "NVDA")
    first = add_holding(client, nvda["id"], 10, 1000).json()["holdings"][0]
    r = client.put(f"/api/stocks/holdings/{first['id']}", json={"shares": "12", "invested": "1500.50"})
    assert r.status_code == 200 and r.json()["holdings"][0]["shares"] == 12 and r.json()["invested"] == 1500.5
    assert client.delete(f"/api/stocks/holdings/{first['id']}").status_code == 204
    assert item(client, "NVDA")["holdings"] == []


def test_holding_values_are_validated(env):
    client, _, _ = env
    nvda_id = item(client, "NVDA")["id"]
    assert add_holding(client, nvda_id, 0).status_code == 422          # no shares
    assert add_holding(client, nvda_id, -2).status_code == 422
    assert add_holding(client, nvda_id, 1, -5).status_code == 422      # negative money
    assert add_holding(client, nvda_id, 1, "10.999").status_code == 422  # more than cents
    assert add_holding(client, 9999, 1).status_code == 404


def test_following_with_a_first_purchase(env):
    client, market, _ = env
    market.facts["MSFT"] = fact("MSFT", "Microsoft Corporation", ndx=True)
    market.histories["MSFT"] = history(350, 520, 400)
    get_watch(client)
    ok = client.post("/api/stocks/watchlist", json={"symbol": "msft", "shares": "3", "invested": "1000"})
    card = ok.json()
    assert ok.status_code == 201 and card["symbol"] == "MSFT" and card["shares"] == 3
    assert card["value"] == pytest.approx(1200.0) and card["profit"] == pytest.approx(200.0)
    bare = client.post("/api/stocks/watchlist", json={"symbol": "ANT"})  # already followed
    assert bare.status_code == 409


def test_unfollowing_removes_its_purchases_too(env):
    client, _, factory = env
    nvda = item(client, "NVDA")
    add_holding(client, nvda["id"], 10, 1000)
    assert client.delete(f"/api/stocks/watchlist/{nvda['id']}").status_code == 204
    with factory() as db:
        assert db.scalars(select(Holding)).all() == []


def test_adding_stocks_checks_nasdaq(env):
    client, market, _ = env
    market.facts["MSFT"] = fact("MSFT", "Microsoft Corporation", ndx=True)
    market.histories["MSFT"] = history(350, 520, 400)
    get_watch(client)
    assert client.post("/api/stocks/watchlist", json={"symbol": "msft"}).status_code == 201
    assert client.post("/api/stocks/watchlist", json={"symbol": "MSFT"}).status_code == 409
    nyse = client.post("/api/stocks/watchlist", json={"symbol": "IBM"})
    assert nyse.status_code == 400 and "not NASDAQ" in nyse.json()["detail"]
    assert client.post("/api/stocks/watchlist", json={"symbol": "ZZZZQ"}).status_code == 404
    assert client.post("/api/stocks/watchlist", json={"symbol": "bad symbol!"}).status_code == 422


def test_each_person_has_their_own_watchlist_and_purchases(env):
    client, _, _ = env
    a_nvda = item(client, "NVDA", "user-a")
    row = add_holding(client, a_nvda["id"], 5, 500, "user-a").json()["holdings"][0]
    assert item(client, "NVDA", "user-b")["holdings"] == []
    h = {"X-Test-User": "user-b"}
    # user-b cannot add to, change or remove user-a's things
    assert add_holding(client, a_nvda["id"], 1, 1, "user-b").status_code == 404
    assert client.put(f"/api/stocks/holdings/{row['id']}", json={"shares": "9"}, headers=h).status_code == 404
    assert client.delete(f"/api/stocks/holdings/{row['id']}", headers=h).status_code == 404
    assert client.delete(f"/api/stocks/watchlist/{a_nvda['id']}", headers=h).status_code == 404
    assert item(client, "NVDA", "user-a")["holdings"][0]["shares"] == 5


def test_a_stock_that_cannot_be_fetched_shows_an_error_not_an_endless_spinner(env):
    client, market, _ = env
    market.broken.add("NVDA")
    items = {i["symbol"]: i for i in get_watch(client)["items"]}
    assert items["ANT"]["status"] == "ready"
    assert items["NVDA"]["status"] == "error" and items["NVDA"]["stats"] is None and items["NVDA"]["value"] is None


def test_refreshing_replaces_the_days_it_fetched(env):
    client, market, factory = env
    get_watch(client)
    market.histories["NVDA"] = history(100, 110, 105, n=40)
    svc.refresh_symbol(factory, market, "NVDA", years=1)
    with factory() as db:
        # the 40 fresh days replaced their old rows; the 210 older days from the first load are kept
        assert len(db.scalars(select(StockPrice).where(StockPrice.symbol == "NVDA")).all()) == 250
        assert db.get(StockInfo, "NVDA").last_price == 105


# ---- five years of history, one-year numbers ---------------------------------------------

def five_year_history(old_price: float, last_year_low: float, now: float) -> list[tuple[date, Decimal]]:
    """~4 years at `old_price` (a bargain price long ago), then a year dipping to `last_year_low` and back to `now`."""
    older = [(LAST_DAY - timedelta(days=1500 - i), Decimal(str(old_price))) for i in range(1100)]
    return older + history(last_year_low, last_year_low * 1.5, now, n=300)


def test_one_year_figures_ignore_older_history_which_is_kept_for_the_charts(env):
    client, market, factory = env
    market.histories["NVDA"] = five_year_history(old_price=20, last_year_low=100, now=110)
    nvda = item(client, "NVDA")
    assert nvda["stats"]["low"] == 100.0  # not the $20 from years ago
    assert nvda["stats"]["days"] <= 366 and nvda["stats"]["first_day"] > str(LAST_DAY - timedelta(days=366))
    assert len(nvda["history"]) == 1400   # but the charts get everything stored
    assert nvda["history"][0][1] == 20.0
    with factory() as db:
        assert db.get(StockInfo, "NVDA").history_years == 5


def test_followed_stocks_and_the_market_list_both_fetch_five_years(env):
    client, market, _ = env
    market.universe = [{"symbol": "AAA", "name": "AAA Corp", "market_cap": 5e11}]
    market.histories["AAA"] = history(50, 70, 52, n=250)
    get_watch(client)
    client.get("/api/stocks/discover")
    calls = dict(market.history_calls)
    assert calls["NVDA"] > 365 * 4 and calls["AAA"] > 365 * 4  # longer ranking ranges need the history too


def test_a_one_year_refresh_never_shrinks_stored_history(env):
    client, market, factory = env
    market.histories["NVDA"] = five_year_history(20, 100, 110)
    get_watch(client)
    svc.refresh_symbol(factory, market, "NVDA", years=1)  # e.g. the daily market-list refresh
    with factory() as db:
        assert len(db.scalars(select(StockPrice).where(StockPrice.symbol == "NVDA")).all()) == 1400
        assert db.get(StockInfo, "NVDA").history_years == 5


def test_a_stock_stored_with_one_year_is_topped_up_when_it_gets_followed(env):
    client, market, factory = env
    market.histories["NVDA"] = five_year_history(20, 100, 110)
    svc.refresh_symbol(factory, market, "NVDA", years=1)  # in the market list: one year only
    with factory() as db:
        assert db.get(StockInfo, "NVDA").history_years == 1
    nvda = item(client, "NVDA")  # now someone follows it: the page asks for five
    assert len(nvda["history"]) == 1400


# ---- the ranking page: pages, followed state ---------------------------------------------

def universe(market, specs):
    """specs: symbol -> (low, high, now, market cap in $B, days)"""
    market.universe = [
        {"symbol": s, "name": f"{s} Corp", "market_cap": cap * 1e9} for s, (_, _, _, cap, _) in specs.items()
    ]
    for s, (low, high, now, _, days) in specs.items():
        market.histories[s] = history(low, high, now, n=days)


def discover(client, user="user-a", **params):
    return client.get("/api/stocks/discover", params=params, headers={"X-Test-User": user}).json()


def test_discovery_ranks_by_closeness_to_the_one_year_low(env):
    client, market, _ = env
    universe(market, {
        "AAA": (50, 70, 52, 400, 250),    # 10%  -> deepest
        "BBB": (50, 70, 60, 900, 250),    # 50%
        "CCC": (50, 70, 69, 100, 250),    # 95%
        "NEW": (10, 20, 10, 800, 30),     # only 30 days of history -> not ranked
    })
    data = discover(client)
    assert [(i["rank"], i["symbol"]) for i in data["items"]] == [(1, "AAA"), (2, "BBB"), (3, "CCC")]
    assert data["items"][0]["stats"]["position"] == pytest.approx(0.10, abs=1e-6)
    assert data["total"] == 3 and data["universe_total"] == 4 and data["loaded"] == 4 and data["loading"] is False
    assert 2 <= len(data["items"][0]["spark"]) <= 64
    assert data["min_days"] == svc.MIN_DAYS_FOR_RANKING


def test_the_ranking_can_look_at_the_low_of_several_years(env):
    client, market, _ = env
    # AAA: $20 long ago, then a year from $100 to $150, now $110: near its 1-year low, well up its 3-year range
    # BBB: $200 long ago, then the same year, now $140: near its 1-year high, but low in its 3-year range
    market.histories["AAA"] = five_year_history(20, 100, 110)
    market.histories["BBB"] = five_year_history(200, 100, 140)
    market.universe = [{"symbol": s, "name": f"{s} Corp", "market_cap": 5e11} for s in ("AAA", "BBB")]
    one = discover(client, years=1)
    assert [i["symbol"] for i in one["items"]] == ["AAA", "BBB"] and one["years"] == 1
    three = discover(client, years=3)
    assert three["years"] == 3 and [i["symbol"] for i in three["items"]] == ["BBB", "AAA"]
    by = {i["symbol"]: i["stats"] for i in three["items"]}
    assert by["AAA"]["low"] == 20.0 and by["BBB"]["high"] == 200.0  # the old prices count in a 3-year range
    assert by["BBB"]["position"] < by["AAA"]["position"]
    assert client.get("/api/stocks/discover", params={"years": 6}).status_code == 422


def test_followed_companies_stay_in_the_list_marked_as_followed(env):
    client, market, _ = env
    market.facts["AAA"] = fact("AAA", "AAA Corp", ndx=True)
    universe(market, {"AAA": (50, 70, 52, 400, 250), "BBB": (50, 70, 60, 900, 250)})
    get_watch(client)
    before = discover(client)
    assert [(i["symbol"], i["followed"], i["watch_id"]) for i in before["items"]] == [("AAA", False, None), ("BBB", False, None)]

    followed = client.post("/api/stocks/watchlist", json={"symbol": "AAA"}).json()
    after = discover(client)
    assert [i["symbol"] for i in after["items"]] == ["AAA", "BBB"]            # still listed, same order
    assert [(i["followed"], i["watch_id"]) for i in after["items"]] == [(True, followed["id"]), (False, None)]
    assert discover(client, "user-b")["items"][0]["followed"] is False       # other people see their own state

    assert client.delete(f"/api/stocks/watchlist/{followed['id']}").status_code == 204
    assert discover(client)["items"][0]["followed"] is False                  # unfollowed again


def test_discovery_is_paged(env):
    client, market, _ = env
    universe(market, {f"S{i:02d}": (50, 70, 51 + i * 0.5, 300, 250) for i in range(25)})  # S00 deepest
    p1 = discover(client, page_size=10)
    assert (p1["page"], p1["page_size"], p1["total"]) == (1, 10, 25)
    assert [i["rank"] for i in p1["items"]] == list(range(1, 11)) and p1["items"][0]["symbol"] == "S00"
    p2 = discover(client, page=2, page_size=10)
    assert [i["rank"] for i in p2["items"]] == list(range(11, 21)) and p2["items"][0]["symbol"] == "S10"
    p3 = discover(client, page=3, page_size=10)
    assert [i["symbol"] for i in p3["items"]] == [f"S{i:02d}" for i in range(20, 25)]
    assert discover(client, page=9, page_size=10)["items"] == []                # past the end: empty, not an error
    assert len(discover(client)["items"]) == 10                                 # 10 is the default
    assert len(discover(client, page_size=50)["items"]) == 25
    assert client.get("/api/stocks/discover", params={"page_size": 51}).status_code == 422
    assert client.get("/api/stocks/discover", params={"page": 0}).status_code == 422


def test_discovery_can_require_a_minimum_company_size(env):
    client, market, _ = env
    universe(market, {"AAA": (50, 70, 52, 40, 250), "BBB": (50, 70, 60, 900, 250)})
    assert [i["symbol"] for i in discover(client, min_market_cap=100e9)["items"]] == ["BBB"]
    assert discover(client, min_market_cap=100e9)["total"] == 1


def test_parse_screener_keeps_nasdaq_companies_worth_the_minimum():
    from app.marketdata import parse_screener

    payload = {"data": {"table": {"rows": [
        {"symbol": "big", "name": "Big Inc. Common Stock", "marketCap": "2,500,000,000", "sector": "Technology", "industry": "Software"},
        {"symbol": "TINY", "name": "Tiny Corp", "marketCap": "900,000,000"},
        {"symbol": "NOCAP", "name": "No Cap", "marketCap": ""},
        {"symbol": "BAD SYM!", "name": "Junk", "marketCap": "5,000,000,000"},
    ]}}}
    assert parse_screener(payload, 1e9) == [
        {"symbol": "BIG", "name": "Big Inc.", "market_cap": 2.5e9, "sector": "Technology", "industry": "Software"}
    ]
    assert parse_screener({"data": None}) == []


def test_the_one_billion_universe_is_a_separate_ranking(env):
    client, market, _ = env
    market.broad = [
        {"symbol": "MID", "name": "Mid Co", "market_cap": 3e9, "sector": "", "industry": ""},
        {"symbol": "TOP", "name": "Top Co", "market_cap": 900e9, "sector": "", "industry": ""},
    ]
    market.histories.update({"MID": history(50, 70, 52), "TOP": history(50, 70, 60)})
    market.universe = [{"symbol": "NVDA", "name": "NVIDIA", "market_cap": 3e12}]
    data = discover(client, universe="nasdaq1b", min_market_cap=1e9)
    assert [(i["rank"], i["symbol"]) for i in data["items"]] == [(1, "MID"), (2, "TOP")]
    assert data["universe_total"] == 2 and data["loaded"] == 2 and data["loading"] is False
    # the default universe is still the NASDAQ-100, and does not list the $1B+ companies
    assert [i["symbol"] for i in discover(client)["items"]] == ["NVDA"]
    assert client.get("/api/stocks/discover", params={"universe": "nasdaq2"}).status_code == 422


def test_discovery_can_cap_the_company_size(env):
    client, market, _ = env
    universe(market, {"AAA": (50, 70, 52, 40, 250), "BBB": (50, 70, 60, 900, 250), "CCC": (50, 70, 65, 300, 250)})
    assert [i["symbol"] for i in discover(client, max_market_cap=500e9)["items"]] == ["AAA", "CCC"]
    both = discover(client, min_market_cap=100e9, max_market_cap=500e9)
    assert [i["symbol"] for i in both["items"]] == ["CCC"] and both["total"] == 1


def test_a_company_with_two_share_classes_appears_once(env):
    client, market, _ = env
    universe(market, {"AAA": (50, 70, 52, 400, 250), "AAB": (50, 70, 53, 400, 250), "CCC": (50, 70, 60, 400, 250)})
    market.universe[0]["name"] = market.universe[1]["name"] = "Alpha Inc."  # same company, two classes
    data = discover(client)
    assert [i["symbol"] for i in data["items"]] == ["AAA", "CCC"] and data["total"] == 2


def test_discovery_reports_loading_while_the_market_list_is_empty(env):
    client, market, _ = env
    market.universe = []
    data = discover(client)
    assert data["items"] == [] and data["loading"] is True and data["universe_total"] == 0


def test_search_returns_stocks_and_remembers_recent_answers(env):
    client, market, _ = env
    market.hits = [{"symbol": "NVDA", "name": "NVIDIA Corporation"}]
    assert client.get("/api/stocks/search", params={"q": "nvid"}).json() == [{"symbol": "NVDA", "name": "NVIDIA Corporation"}]
    market.hits = []  # the market data changes, but the same question is answered from memory
    assert client.get("/api/stocks/search", params={"q": "NVID"}).json() == [{"symbol": "NVDA", "name": "NVIDIA Corporation"}]
    assert client.get("/api/stocks/search", params={"q": "n"}).status_code == 422


# ---- moving old single share counts into purchases ---------------------------------------

def test_old_share_counts_become_purchases_without_a_cost(tmp_path):
    from sqlalchemy import text

    from app.database import migrate_shares_to_holdings

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE watch_items (id INTEGER PRIMARY KEY, user_id VARCHAR(64), symbol VARCHAR(16), name VARCHAR(200), shares NUMERIC(18,4), created_at DATETIME)"))
        conn.execute(text("INSERT INTO watch_items VALUES (1,'u','ANT','Anthropic',25,NULL),(2,'u','NVDA','NVIDIA',0,NULL),(3,'v','ANT','Anthropic',1.5,NULL)"))
    Base.metadata.create_all(engine)  # creates `holdings`, leaves the old table alone

    migrate_shares_to_holdings(engine)
    migrate_shares_to_holdings(engine)  # a second run does nothing

    with engine.connect() as conn:
        rows = conn.execute(text("SELECT user_id, watch_item_id, CAST(shares AS REAL), invested FROM holdings ORDER BY watch_item_id")).all()
        columns = [r[1] for r in conn.execute(text("PRAGMA table_info(watch_items)"))]
    assert [tuple(r) for r in rows] == [("u", 1, 25.0, None), ("v", 3, 1.5, None)]  # the zero-share row gets none
    assert "shares" not in columns


# ---- many threads writing at once (MySQL deadlocked and double-inserted before this) -----------

def test_parallel_refreshes_and_universe_loading_do_not_collide(tmp_path):
    import threading

    from app.models import StockInfo as Info

    engine = create_engine(f"sqlite:///{tmp_path / 'stocks.db'}", connect_args={"check_same_thread": False, "timeout": 30})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    symbols = [f"S{i:02d}" for i in range(16)] + ["NVDA"]
    market = FakeMarket()
    market.universe = [{"symbol": s, "name": f"{s} Corp", "market_cap": 1e11} for s in symbols]
    for s in symbols:
        market.histories[s] = history(50, 70, 52, n=60)
    svc.set_market_client(market)
    svc._universe_checked = False

    errors: list[Exception] = []
    start = threading.Barrier(len(symbols) + 1)

    def refresh(symbol):
        start.wait()
        try:
            svc.refresh_symbol(factory, market, symbol, with_info=True)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def load_universe():
        start.wait()
        try:
            with factory() as db:
                svc.ensure_universe(db)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=refresh, args=(s,)) for s in symbols] + [threading.Thread(target=load_universe)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    svc.set_market_client(None)

    assert errors == []
    with factory() as db:
        assert len(db.scalars(select(Info)).all()) == len(symbols)
        assert len(db.scalars(select(StockPrice)).all()) == len(symbols) * 60


# ---- sector groups ---------------------------------------------------------------------------

def test_followed_stocks_carry_their_sector_groups(env):
    client, _, _ = env
    assert item(client, "ANT")["sectors"] == ["AI", "Software & cloud"]
    assert item(client, "NVDA")["sectors"] == ["AI", "Chips"]


def test_unclassified_stocks_get_nasdaqs_own_label_fetched_once(env):
    client, market, _ = env
    market.facts["RIVN"] = fact("RIVN", "Rivian Automotive, Inc.")
    market.histories["RIVN"] = history(10, 20, 12)
    market.profiles["RIVN"] = {"sector": "Industrials", "industry": "Auto Manufacturing"}
    get_watch(client)
    assert client.post("/api/stocks/watchlist", json={"symbol": "RIVN"}).json()["sectors"] == ["Autos & mobility"]
    get_watch(client)
    assert market.profile_calls == ["RIVN"]  # hand-classified stocks (ANT, NVDA) never ask; RIVN asked once


def test_a_stock_nasdaq_has_no_profile_for_simply_has_no_groups(env):
    client, market, _ = env
    market.facts["ZZZ"] = fact("ZZZ", "Mystery Corp")
    market.histories["ZZZ"] = history(10, 20, 12)
    get_watch(client)
    assert client.post("/api/stocks/watchlist", json={"symbol": "ZZZ"}).json()["sectors"] == []


def sectors_universe(market):
    universe(market, {
        "NVDA": (50, 70, 52, 3000, 250),  # AI + Chips      10%
        "AMD":  (50, 70, 54, 300, 250),   # AI + Chips      20%
        "QCOM": (50, 70, 56, 200, 250),   # Chips           30%
        "MSFT": (50, 70, 58, 3000, 250),  # AI + Software   40%
        "AMGN": (50, 70, 60, 150, 250),   # Health care     50%
        "COST": (50, 70, 62, 400, 250),   # Consumer        60%
    })


def test_discovery_lists_each_companys_sector_groups_and_counts_per_group(env):
    client, market, _ = env
    sectors_universe(market)
    data = discover(client, page_size=50)
    assert {i["symbol"]: i["sectors"] for i in data["items"]}["NVDA"] == ["AI", "Chips"]
    counts = {s["name"]: s["count"] for s in data["available_sectors"]}
    assert counts["AI"] == 3 and counts["Chips"] == 3 and counts["Software & cloud"] == 1
    assert counts["Health care"] == 1 and counts["Consumer & leisure"] == 1 and counts["Cybersecurity"] == 0
    assert [s["name"] for s in data["available_sectors"]][:2] == ["AI", "Chips"]  # always in the same order


def test_choosing_sectors_filters_the_list_and_keeps_the_ranking(env):
    client, market, _ = env
    sectors_universe(market)
    only_ai = discover(client, page_size=50, sectors=["AI"])
    assert [i["symbol"] for i in only_ai["items"]] == ["NVDA", "AMD", "MSFT"] and only_ai["total"] == 3
    assert [i["rank"] for i in only_ai["items"]] == [1, 2, 3]  # ranked within the filtered list

    # several groups: a company matches if it is in ANY of them
    two = discover(client, page_size=50, sectors=["Health care", "Consumer & leisure"])
    assert [i["symbol"] for i in two["items"]] == ["AMGN", "COST"]
    ai_or_health = discover(client, page_size=50, sectors=["AI", "Health care"])
    assert [i["symbol"] for i in ai_or_health["items"]] == ["NVDA", "AMD", "MSFT", "AMGN"]  # NVDA once, though in AI twice over

    # the counts ignore the sector choice, so you can see what each button would show
    assert {s["name"]: s["count"] for s in only_ai["available_sectors"]}["Health care"] == 1


def test_sector_filter_works_together_with_paging_and_company_size(env):
    client, market, _ = env
    sectors_universe(market)
    page1 = discover(client, page_size=2, sectors=["AI", "Chips"])
    assert [i["symbol"] for i in page1["items"]] == ["NVDA", "AMD"] and page1["total"] == 4  # NVDA, AMD, QCOM, MSFT
    page2 = discover(client, page=2, page_size=2, sectors=["AI", "Chips"])
    assert [i["symbol"] for i in page2["items"]] == ["QCOM", "MSFT"] and page2["items"][0]["rank"] == 3
    big = discover(client, page_size=50, sectors=["AI"], min_market_cap=1e12)
    assert [i["symbol"] for i in big["items"]] == ["NVDA", "MSFT"]
    assert {s["name"]: s["count"] for s in big["available_sectors"]}["Chips"] == 1  # only NVDA is that big


def test_an_unknown_sector_is_refused_not_silently_ignored(env):
    client, _, _ = env
    r = client.get("/api/stocks/discover", params={"sectors": ["AI", "Banana"]})
    assert r.status_code == 422 and "Banana" in r.json()["detail"]


def test_a_sector_nobody_is_in_gives_an_empty_list(env):
    client, market, _ = env
    sectors_universe(market)
    data = discover(client, sectors=["Cybersecurity"])
    assert data["items"] == [] and data["total"] == 0


def test_the_market_list_opens_from_stored_data_while_nasdaq_is_slow(env, monkeypatch):
    client, market, factory = env
    with factory() as db:
        db.add(StockInfo(symbol="NVDA", name="NVIDIA", is_nasdaq100=True))
        db.commit()
    started = threading.Event()
    release = threading.Event()

    def slow_nasdaq100():
        started.set()
        release.wait(10)
        raise MarketDataError("slow")

    market.nasdaq100 = slow_nasdaq100
    loader = svc.UniverseLoader()  # a real background thread this time
    loader.session_factory = factory
    monkeypatch.setattr(svc, "universe_loader", loader)
    try:
        response = client.get("/api/stocks/discover")  # must not wait for NASDAQ
        assert response.status_code == 200 and not release.is_set()
        assert response.json()["loading"] is True and started.wait(2)
    finally:
        release.set()


def test_download_problems_are_kept_in_the_database(env, monkeypatch):
    """The progress banner shows a failure again after the page is left and reopened, or the server restarts."""
    client, market, factory = env

    def blocked():
        raise MarketDataError("NASDAQ: HTTP 429")

    market.screener = lambda *a, **k: blocked()
    first = client.get("/api/stocks/discover?universe=nasdaq1b").json()["progress"]
    assert first["stage"] == "list" and "429" in first["detail"]

    # a new process: nothing in memory, only the database
    monkeypatch.setattr(svc, "fetch_status", svc.FetchStatus())
    again = client.get("/api/stocks/discover?universe=nasdaq1b").json()["progress"]
    assert again["stage"] == "list" and "429" in again["detail"]


def test_a_failed_stock_is_remembered_until_it_downloads(env):
    client, market, factory = env
    with factory() as db:
        db.add(StockInfo(symbol="NVDA", name="NVIDIA", is_nasdaq100=True))
        db.commit()
    svc._universe_checked = True
    market.histories = {}
    client.get("/api/stocks/discover")
    progress = client.get("/api/stocks/discover").json()["progress"]
    assert progress["failed"] == 1 and progress["stage"] == "stalled" and "no prices" in progress["detail"]


# ---- selling a purchase: it moves to the sales record --------------------------------------

def sell(client, holding_id, user="user-a", **over):
    body = {"purchased_on": "2026-01-05", "sold_on": "2026-06-05", "invested": "1000", "proceeds": "1250.75"}
    body.update(over)
    return client.post(f"/api/stocks/holdings/{holding_id}/sell", json=body, headers={"X-Test-User": user})


def test_selling_moves_the_purchase_off_the_card_and_into_sales(env):
    client, _, _ = env
    nvda = item(client, "NVDA")
    add_holding(client, nvda["id"], 10, 1000)
    keep = add_holding(client, nvda["id"], 5, 600).json()["holdings"][1]
    first = item(client, "NVDA")["holdings"][0]
    assert first["bought_on"]  # the default date offered in the sell popup

    r = sell(client, first["id"])
    assert r.status_code == 201
    assert [h["id"] for h in r.json()["holdings"]] == [keep["id"]]  # only the unsold purchase is left

    data = client.get("/api/stocks/sales", headers={"X-Test-User": "user-a"}).json()
    [sale] = data["items"]
    assert (sale["symbol"], sale["shares"], sale["invested"], sale["proceeds"]) == ("NVDA", 10, 1000, 1250.75)
    assert sale["profit"] == 250.75 and sale["profit_pct"] == 25.08
    assert sale["days_held"] == 151 and sale["purchased_on"] == "2026-01-05"
    assert data["total_profit"] == 250.75 and data["sales_without_cost"] == 0


def test_sales_survive_unfollowing_and_totals_add_up(env):
    client, _, _ = env
    nvda = item(client, "NVDA")
    a = add_holding(client, nvda["id"], 10, 1000).json()["holdings"][0]
    sell(client, a["id"], proceeds="1200")                                   # +200
    b = add_holding(client, nvda["id"], 4, 500).json()["holdings"][0]
    sell(client, b["id"], invested="500", proceeds="450", sold_on="2026-07-01")              # -50, newer
    c = add_holding(client, nvda["id"], 2).json()["holdings"][0]
    sell(client, c["id"], invested=None, proceeds="300")                     # cost unknown
    assert client.delete(f"/api/stocks/watchlist/{nvda['id']}").status_code == 204

    data = client.get("/api/stocks/sales", headers={"X-Test-User": "user-a"}).json()
    assert len(data["items"]) == 3 and data["items"][0]["sold_on"] == "2026-07-01"  # newest first
    assert data["total_invested"] == 1500 and data["total_proceeds"] == 1650 and data["total_profit"] == 150
    assert data["total_profit_pct"] == 10 and data["sales_without_cost"] == 1
    unknown = next(i for i in data["items"] if i["invested"] is None)
    assert unknown["profit"] is None and unknown["proceeds"] == 300


def test_sell_is_validated_and_private_to_the_user(env):
    client, _, _ = env
    h = add_holding(client, item(client, "NVDA")["id"], 10, 1000).json()["holdings"][0]
    assert sell(client, h["id"], sold_on="2025-12-31").status_code == 422     # sold before bought
    assert sell(client, h["id"], proceeds="-1").status_code == 422
    assert sell(client, h["id"], user="user-b").status_code == 404            # someone else's purchase
    assert len(item(client, "NVDA")["holdings"]) == 1                          # nothing happened
    assert sell(client, 99999).status_code == 404

    assert sell(client, h["id"]).status_code == 201
    assert sell(client, h["id"]).status_code == 404                            # can't sell it twice
    sale_id = client.get("/api/stocks/sales", headers={"X-Test-User": "user-a"}).json()["items"][0]["id"]
    assert client.get("/api/stocks/sales", headers={"X-Test-User": "user-b"}).json()["items"] == []
    assert client.delete(f"/api/stocks/sales/{sale_id}", headers={"X-Test-User": "user-b"}).status_code == 404
    assert client.delete(f"/api/stocks/sales/{sale_id}", headers={"X-Test-User": "user-a"}).status_code == 204


# ---- paying the sale into an account ---------------------------------------------------------

def make_account(client, name="Investments", opening="2026-01-01", user="user-a"):
    r = client.post("/api/accounts", json={"name": name, "kind": "investment", "opening_balance": "100",
                                           "opening_date": opening}, headers={"X-Test-User": user})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_selling_into_an_account_adds_the_money_and_deleting_the_sale_takes_it_back(env):
    client, _, _ = env
    acct = make_account(client)
    h = add_holding(client, item(client, "NVDA")["id"], 10, 1000).json()["holdings"][0]
    assert sell(client, h["id"], account_id=acct, proceeds="1250.75").status_code == 201

    flows = client.get("/api/cash-flows", headers={"X-Test-User": "user-a"}).json()
    [flow] = flows
    assert (flow["kind"], flow["amount"], flow["account_id"], flow["start_date"], flow["recurrence"]) == \
        ("income", 1250.75, acct, "2026-06-05", "once")
    assert flow["name"] == "Sold 10 NVDA"
    days = client.get("/api/cashflow/days?start=2026-06-04&end=2026-06-06", headers={"X-Test-User": "user-a"}).json()
    before, on_day = (d["balances"][str(acct)] for d in days[:2])
    assert on_day - before == pytest.approx(1250.75)  # the balance jumps on the sell day

    [sale] = client.get("/api/stocks/sales", headers={"X-Test-User": "user-a"}).json()["items"]
    assert sale["account_id"] == acct and sale["account_name"] == "Investments"

    assert client.delete(f"/api/stocks/sales/{sale['id']}", headers={"X-Test-User": "user-a"}).status_code == 204
    assert client.get("/api/cash-flows", headers={"X-Test-User": "user-a"}).json() == []


def test_selling_without_an_account_adds_no_income(env):
    client, _, _ = env
    h = add_holding(client, item(client, "NVDA")["id"], 10, 1000).json()["holdings"][0]
    assert sell(client, h["id"]).status_code == 201
    assert client.get("/api/cash-flows", headers={"X-Test-User": "user-a"}).json() == []
    assert client.get("/api/stocks/sales", headers={"X-Test-User": "user-a"}).json()["items"][0]["account_name"] is None


def test_paying_into_an_account_is_checked_and_nothing_changes_on_refusal(env):
    client, _, _ = env
    mine = make_account(client)
    theirs = make_account(client, "Private", user="user-b")
    late = make_account(client, "Late", opening="2026-09-01")
    h = add_holding(client, item(client, "NVDA")["id"], 10, 1000).json()["holdings"][0]
    assert sell(client, h["id"], account_id=theirs).status_code == 400      # not your account
    assert sell(client, h["id"], account_id=99999).status_code == 400
    assert sell(client, h["id"], account_id=late).status_code == 400        # sold before the account started
    assert sell(client, h["id"], account_id=mine, proceeds="0").status_code == 422  # no money to add
    assert len(item(client, "NVDA")["holdings"]) == 1                         # still unsold
    assert client.get("/api/cash-flows", headers={"X-Test-User": "user-a"}).json() == []


# ---- editing a recorded sale -------------------------------------------------------------------

def sale_body(**over):
    body = {"shares": "10", "purchased_on": "2026-01-05", "sold_on": "2026-06-05", "invested": "1000",
            "proceeds": "1250.75", "account_id": None}
    body.update(over)
    return body


def put_sale(client, sale_id, user="user-a", **over):
    return client.put(f"/api/stocks/sales/{sale_id}", json=sale_body(**over), headers={"X-Test-User": user})


def only_sale(client, user="user-a"):
    return client.get("/api/stocks/sales", headers={"X-Test-User": user}).json()["items"][0]


def flows(client, user="user-a"):
    return client.get("/api/cash-flows", headers={"X-Test-User": user}).json()


def test_editing_a_sale_changes_its_figures_and_the_profit(env):
    client, _, _ = env
    h = add_holding(client, item(client, "NVDA")["id"], 10, 1000).json()["holdings"][0]
    sell(client, h["id"])
    sale_id = only_sale(client)["id"]
    r = put_sale(client, sale_id, shares="8", invested="900", proceeds="1000", sold_on="2026-07-01", purchased_on="2026-02-01")
    assert r.status_code == 200
    out = r.json()
    assert (out["shares"], out["invested"], out["proceeds"], out["profit"], out["profit_pct"]) == (8, 900, 1000, 100, 11.11)
    assert (out["purchased_on"], out["sold_on"], out["days_held"]) == ("2026-02-01", "2026-07-01", 150)
    assert only_sale(client)["proceeds"] == 1000                      # it was saved, not just echoed
    assert put_sale(client, sale_id, invested=None).json()["profit"] is None  # cost can be cleared


def test_editing_keeps_the_account_income_in_step(env):
    client, _, _ = env
    acct = make_account(client)
    other = make_account(client, "Savings")
    h = add_holding(client, item(client, "NVDA")["id"], 10, 1000).json()["holdings"][0]
    sell(client, h["id"])                                              # sold without an account
    sale_id = only_sale(client)["id"]
    assert flows(client) == []

    put_sale(client, sale_id, account_id=acct)                         # link it: income appears
    [f] = flows(client)
    assert (f["account_id"], f["amount"], f["start_date"]) == (acct, 1250.75, "2026-06-05")

    put_sale(client, sale_id, account_id=other, proceeds="1300", sold_on="2026-06-10", shares="9")
    [f] = flows(client)                                                # the same item, changed
    assert (f["account_id"], f["amount"], f["start_date"], f["name"]) == (other, 1300, "2026-06-10", "Sold 9 NVDA")
    assert only_sale(client)["account_name"] == "Savings"

    put_sale(client, sale_id, account_id=None)                         # unlink it: income goes away
    assert flows(client) == [] and only_sale(client)["account_id"] is None


def test_editing_a_sale_is_validated_and_private(env):
    client, _, _ = env
    acct = make_account(client)
    h = add_holding(client, item(client, "NVDA")["id"], 10, 1000).json()["holdings"][0]
    sell(client, h["id"], account_id=acct)
    sale_id = only_sale(client)["id"]
    assert put_sale(client, sale_id, sold_on="2025-12-31").status_code == 422
    assert put_sale(client, sale_id, shares="0").status_code == 422
    assert put_sale(client, sale_id, account_id=acct, proceeds="0").status_code == 422
    assert put_sale(client, sale_id, account_id=99999).status_code == 400
    assert put_sale(client, sale_id, user="user-b").status_code == 404
    assert put_sale(client, 99999).status_code == 404
    assert only_sale(client)["proceeds"] == 1250.75 and flows(client)[0]["amount"] == 1250.75  # nothing changed
