from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.cashflow import compute_days, occurrences


def occ(recurrence, first, last, start, end, interval=1):
    return list(occurrences(recurrence, interval, first, last, start, end))


def test_once_inside_and_outside_range():
    d = date(2026, 12, 25)
    assert occ("once", d, None, date(2026, 12, 1), date(2026, 12, 31)) == [d]
    assert occ("once", d, None, date(2027, 1, 1), date(2027, 1, 31)) == []
    assert occ("once", d, None, date(2026, 11, 1), date(2026, 11, 30)) == []


def test_daily_with_interval_starts_on_grid_inside_range():
    # every 3 days from Dec 1: 1, 4, 7, 10, ...; range starts on the 5th
    got = occ("daily", date(2026, 12, 1), None, date(2026, 12, 5), date(2026, 12, 12), interval=3)
    assert got == [date(2026, 12, 7), date(2026, 12, 10)]


def test_weekly_keeps_weekday_and_respects_end_date():
    got = occ("weekly", date(2026, 12, 5), date(2026, 12, 19), date(2026, 12, 1), date(2027, 1, 31))
    assert got == [date(2026, 12, 5), date(2026, 12, 12), date(2026, 12, 19)]


def test_monthly_on_31st_clamps_to_month_end_without_drifting():
    got = occ("monthly", date(2027, 1, 31), None, date(2027, 1, 1), date(2027, 5, 31))
    assert got == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
        date(2027, 5, 31),
    ]


def test_monthly_range_far_after_start_and_interval():
    # every 2 months from 2020-01-15; Jan 2030 is 120 months later (on the grid), Feb isn't
    got = occ("monthly", date(2020, 1, 15), None, date(2030, 1, 1), date(2030, 4, 30), interval=2)
    assert got == [date(2030, 1, 15), date(2030, 3, 15)]


def test_yearly_feb_29_falls_back_to_feb_28():
    got = occ("yearly", date(2024, 2, 29), None, date(2024, 1, 1), date(2028, 12, 31))
    assert got == [date(2024, 2, 29), date(2025, 2, 28), date(2026, 2, 28), date(2027, 2, 28), date(2028, 2, 29)]


def account(id, opening_date, opening_balance="0"):
    return SimpleNamespace(id=id, opening_date=opening_date, opening_balance=Decimal(opening_balance))


def flow(id, kind, amount, account_id, start, recurrence="once", to=None, end=None, interval=1):
    return SimpleNamespace(
        id=id, name=f"f{id}", kind=kind, amount=Decimal(amount), account_id=account_id,
        to_account_id=to, recurrence=recurrence, interval=interval, start_date=start,
        end_date=end, color="#000000", marker_color="",
    )


def test_balances_accumulate_from_opening_date_across_accounts():
    budget, savings = account(1, date(2026, 12, 1), "1000"), account(2, date(2026, 12, 1))
    flows = [
        flow(1, "income", "5000", 1, date(2026, 11, 25), "monthly"),  # Nov 25 is before opening
        flow(2, "expense", "100", 1, date(2026, 12, 1), "weekly"),
        flow(3, "transfer", "2000", 1, date(2026, 12, 26), to=2),
    ]
    days = {d["date"]: d for d in compute_days([budget, savings], flows, date(2026, 11, 30), date(2026, 12, 31))}

    assert days["2026-11-30"]["balances"] == {"1": None, "2": None}  # before opening
    assert days["2026-12-01"]["balances"]["1"] == 900  # 1000 - 100
    assert days["2026-12-25"]["balances"]["1"] == 900 - 300 + 5000  # weekly on 8, 15, 22 + salary
    assert days["2026-12-26"]["balances"] == {"1": 3600.0, "2": 2000.0}
    assert days["2026-12-29"]["balances"]["1"] == 3500  # weekly on 29
    assert [i["flow_id"] for i in days["2026-12-26"]["items"]] == [3]


def test_balance_before_range_start_is_carried_in():
    budget = account(1, date(2020, 1, 1), "0")
    flows = [flow(1, "income", "10", 1, date(2020, 1, 1), "daily")]
    days = compute_days([budget], flows, date(2020, 1, 10), date(2020, 1, 10))
    assert days[0]["balances"] == {"1": 100.0}
    assert days[0]["deltas"] == {"1": 10.0}


def test_flows_before_opening_are_not_listed_and_deltas_match_balances():
    budget = account(1, date(2026, 12, 11), "0")
    flows = [flow(1, "income", "38000", 1, date(2026, 12, 1), "monthly")]
    days = {d["date"]: d for d in compute_days([budget], flows, date(2026, 12, 1), date(2027, 1, 1))}
    assert days["2026-12-01"]["items"] == [] and days["2026-12-01"]["deltas"] == {}
    assert days["2027-01-01"]["deltas"] == {"1": 38000.0}
    assert days["2027-01-01"]["balances"]["1"] == 38000
