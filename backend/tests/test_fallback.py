"""Market data comes from the first source that works: NASDAQ, then Yahoo."""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app import yahoo
from app.marketdata import FallbackClient, MarketDataError, NotSupported


class Source:
    def __init__(self, name, fail=False, unsupported=False, answer="ok"):
        self.name, self.fail, self.unsupported, self.answer, self.calls = name, fail, unsupported, answer, 0

    def quote(self, symbol):
        self.calls += 1
        if self.unsupported:
            raise NotSupported("no")
        if self.fail:
            raise MarketDataError("down")
        return (self.answer, symbol)


def test_the_first_working_source_is_used():
    a, b = Source("A", answer="a"), Source("B", answer="b")
    assert FallbackClient([a, b]).quote("X") == ("a", "X") and b.calls == 0


def test_a_failing_source_hands_over_to_the_next_and_is_then_left_alone():
    a, b = Source("A", fail=True), Source("B", answer="b")
    client = FallbackClient([a, b], cooldown=60)
    assert client.quote("X") == ("b", "X")
    assert client.quote("Y") == ("b", "Y")
    assert a.calls == 1  # not asked again for every stock while it is down


def test_the_chain_goes_on_to_a_third_source():
    a, b, c = Source("A", fail=True), Source("B", fail=True), Source("C", answer="c")
    assert FallbackClient([a, b, c]).quote("X") == ("c", "X")


def test_a_source_that_cannot_do_a_call_is_skipped_without_being_marked_down():
    a, b = Source("A", unsupported=True), Source("B", answer="b")
    client = FallbackClient([a, b])
    client.quote("X"), client.quote("Y")
    assert a.calls == 2


def test_everything_down_fails_at_once_and_everything_is_tried_again_after_the_cooldown():
    a, b = Source("A", fail=True), Source("B", fail=True)
    client = FallbackClient([a, b], cooldown=60)
    with pytest.raises(MarketDataError):
        client.quote("X")
    with pytest.raises(MarketDataError):  # no waiting on dead sources
        client.quote("X")
    assert a.calls == 1 and b.calls == 1
    client._down.clear()  # the cooldown has passed
    with pytest.raises(MarketDataError):
        client.quote("X")
    assert a.calls == 2 and b.calls == 2


def test_a_recovered_source_is_used_again_after_the_cooldown():
    a, b = Source("A", fail=True), Source("B", answer="b")
    client = FallbackClient([a, b], cooldown=0)
    client.quote("X")
    a.fail, a.answer = False, "a"
    assert client.quote("X") == ("a", "X")


# ---- parsing Yahoo's JSON ----------------------------------------------------------------

def chart(closes, stamps, **meta):
    return {"chart": {"result": [{
        "meta": {"symbol": "NVDA", "longName": "NVIDIA Corporation", "fullExchangeName": "NasdaqGS",
                 "instrumentType": "EQUITY", "regularMarketPrice": 137.77, "regularMarketTime": stamps[-1], **meta},
        "timestamp": stamps,
        "indicators": {"quote": [{"close": closes}]},
    }]}}


# 14:30 UTC = 09:30 New York in December
MON, TUE, WED = 1797258600, 1797345000, 1797431400  # Dec 14, 15, 16 2026


def test_history_skips_missing_closes_and_the_unfinished_day():
    payload = chart([100.123456, None, 120.5], [MON, TUE, WED])
    evening = datetime(2026, 12, 16, 23, 0, tzinfo=timezone.utc)  # 18:00 New York: the 16th is final
    assert yahoo.parse_chart_history(payload, now=evening) == [
        (date(2026, 12, 14), Decimal("100.1235")), (date(2026, 12, 16), Decimal("120.5"))]
    midday = datetime(2026, 12, 16, 17, 0, tzinfo=timezone.utc)  # 12:00 New York: still trading
    assert [d for d, _ in yahoo.parse_chart_history(payload, now=midday)] == [date(2026, 12, 14)]


def test_quote_info_and_symbols():
    payload = chart([1.0], [WED])
    assert yahoo.parse_chart_quote(payload) == (137.77, date(2026, 12, 16))
    assert yahoo.parse_chart_info(payload) == {
        "symbol": "NVDA", "name": "NVIDIA Corporation", "exchange": "NasdaqGS", "is_nasdaq": True}
    nyse = chart([1.0], [WED], symbol="IBM", fullExchangeName="NYSE")
    assert yahoo.parse_chart_info(nyse)["is_nasdaq"] is False
    assert yahoo.yahoo_symbol("brk.b") == "BRK-B"
    with pytest.raises(MarketDataError):
        yahoo.parse_chart_quote({"chart": {"result": None}})


def test_search_and_profile():
    payload = {"quotes": [
        {"symbol": "NVDA", "quoteType": "EQUITY", "exchange": "NMS", "longname": "NVIDIA Corporation",
         "sector": "Technology", "industry": "Semiconductors"},
        {"symbol": "SNVDA=F", "quoteType": "FUTURE", "exchange": "CME"},
        {"symbol": "IBM", "quoteType": "EQUITY", "exchange": "NYQ"},
    ]}
    assert yahoo.parse_search_hits(payload) == [{"symbol": "NVDA", "name": "NVIDIA Corporation"}]
    assert yahoo.parse_search_profile(payload, "nvda") == {"sector": "Technology", "industry": "Semiconductors"}
    assert yahoo.parse_search_profile(payload, "AAPL") is None
