"""Recurrence expansion and day-by-day balance calculation for cash flows."""

from calendar import monthrange
from collections import defaultdict
from collections.abc import Iterable, Iterator
from datetime import date, timedelta
from decimal import Decimal

from .models import Account, CashFlow


def add_months(d: date, months: int, day: int) -> date:
    """Shift d by `months`, landing on `day` clamped to the month's length (31 -> last day)."""
    total = d.year * 12 + d.month - 1 + months
    year, month = divmod(total, 12)
    month += 1
    return date(year, month, min(day, monthrange(year, month)[1]))


def occurrences(
    recurrence: str,
    interval: int,
    first: date,
    last: date | None,
    range_start: date,
    range_end: date,
) -> Iterator[date]:
    """Dates on which a flow occurs, limited to [range_start, range_end]."""
    lo = max(first, range_start)
    hi = range_end if last is None else min(last, range_end)
    if hi < lo:
        return

    if recurrence == "once":
        if first >= lo:
            yield first
        return

    if recurrence in ("daily", "weekly"):
        step = interval * (7 if recurrence == "weekly" else 1)
        skip = -(-(lo - first).days // step)  # ceil: first occurrence on or after lo
        d = first + timedelta(days=skip * step)
        while d <= hi:
            yield d
            d += timedelta(days=step)
        return

    # monthly / yearly: always computed from the first date so clamped days don't drift
    months = interval * (12 if recurrence == "yearly" else 1)
    elapsed = (lo.year - first.year) * 12 + lo.month - first.month
    n = max(0, elapsed // months - 1)
    while True:
        d = add_months(first, n * months, first.day)
        if d > hi:
            return
        if d >= lo:
            yield d
        n += 1


def _effects(flow: CashFlow) -> list[tuple[int, Decimal]]:
    if flow.kind == "income":
        return [(flow.account_id, flow.amount)]
    if flow.kind == "expense":
        return [(flow.account_id, -flow.amount)]
    return [(flow.account_id, -flow.amount), (flow.to_account_id, flow.amount)]


def _item(flow: CashFlow) -> dict:
    return {
        "flow_id": flow.id,
        "name": flow.name,
        "kind": flow.kind,
        "amount": float(flow.amount),
        "account_id": flow.account_id,
        "to_account_id": flow.to_account_id,
        "color": flow.color,
        "marker_color": flow.marker_color or "",
    }


def compute_days(
    accounts: Iterable[Account], flows: Iterable[CashFlow], start: date, end: date
) -> list[dict]:
    """Per day: end-of-day balance per account (None before its opening date), the amount
    applied to each account that day, and the flows that changed at least one open account."""
    accounts = list(accounts)
    opening = {a.id: a.opening_date for a in accounts}
    first_day = min([start, *opening.values()])

    deltas: dict[date, dict[int, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    items: dict[date, list[dict]] = defaultdict(list)
    for flow in flows:
        for d in occurrences(
            flow.recurrence, flow.interval, flow.start_date, flow.end_date, first_day, end
        ):
            applied = False
            for account_id, amount in _effects(flow):
                if account_id in opening and d >= opening[account_id]:
                    deltas[d][account_id] += amount
                    applied = True
            if applied and d >= start:
                items[d].append(_item(flow))

    balance: dict[int, Decimal | None] = {a.id: None for a in accounts}
    days = []
    d = first_day
    while d <= end:
        for a in accounts:
            if d == a.opening_date:
                balance[a.id] = a.opening_balance
            if balance[a.id] is not None:
                balance[a.id] += deltas[d][a.id] if d in deltas else 0
        if d >= start:
            days.append(
                {
                    "date": d.isoformat(),
                    "balances": {
                        str(k): (None if v is None else float(v)) for k, v in balance.items()
                    },
                    "deltas": {str(k): float(v) for k, v in deltas[d].items()} if d in deltas else {},
                    "items": items.get(d, []),
                }
            )
        d += timedelta(days=1)
    return days
