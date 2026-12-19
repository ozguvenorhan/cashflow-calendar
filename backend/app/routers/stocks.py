from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import stocks_service as svc
from ..auth import CurrentUser, current_user
from ..database import get_db
from ..marketdata import MarketDataError
from ..models import Holding, StockInfo, User, WatchItem
from ..sectors import THEMES, tags_for
from ..schemas import (
    DiscoverItemOut,
    DiscoverOut,
    HoldingIn,
    HoldingOut,
    SearchHitOut,
    SectorCount,
    StockStatsOut,
    WatchAdd,
    WatchItemOut,
    WatchlistOut,
)

router = APIRouter(prefix="/api/stocks", tags=["stocks"])


def _stats_out(info: StockInfo | None) -> StockStatsOut | None:
    stats = svc.stats_from_info(info) if info else None
    return StockStatsOut(**stats) if stats else None


def _seed_starter_stocks(db: Session, user_id: str) -> None:
    """New users start out following Anthropic and NVIDIA (once, so removing them sticks)."""
    row = db.get(User, user_id)
    if row is None or row.watchlist_seeded:
        return
    for symbol, name in svc.STARTER_STOCKS:
        exists = db.scalar(select(WatchItem).where(WatchItem.user_id == user_id, WatchItem.symbol == symbol))
        if exists is None:
            db.add(WatchItem(user_id=user_id, symbol=symbol, name=name))
    row.watchlist_seeded = True
    db.commit()


def _round(value: float | None) -> float | None:
    """Money to the cent, halves rounding up (701.415 is 701.42, which float rounding gets wrong)."""
    if value is None:
        return None
    return float(Decimal(repr(round(value, 6))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _holding_out(h: Holding, price: float | None) -> HoldingOut:
    shares = float(h.shares)
    invested = None if h.invested is None else float(h.invested)
    value = None if price is None else _round(shares * price)
    # Worked out from the rounded worth, so worth - paid always equals the profit shown beside it.
    profit = None if value is None or invested is None else _round(value - invested)
    return HoldingOut(
        id=h.id,
        shares=shares,
        invested=invested,
        value=value,
        profit=profit,
        profit_pct=_round(profit / invested * 100) if profit is not None and invested else None,
    )


def _watch_items_out(db: Session, items: list[WatchItem]) -> list[WatchItemOut]:
    symbols = [i.symbol for i in items]
    infos = {i.symbol: i for i in db.scalars(select(StockInfo).where(StockInfo.symbol.in_(symbols)))}
    closes = svc.closes_for(db, symbols)
    failed = svc.refresher.failed(symbols)
    held: dict[int, list[Holding]] = {i.id: [] for i in items}
    for h in db.scalars(select(Holding).where(Holding.watch_item_id.in_(list(held))).order_by(Holding.id)):
        held[h.watch_item_id].append(h)

    out = []
    for item in items:
        info = infos.get(item.symbol)
        stats = _stats_out(info)
        price = stats.price if stats else None
        holdings = [_holding_out(h, price) for h in held[item.id]]
        priced = [h for h in holdings if h.invested is not None]
        shares = sum(h.shares for h in holdings)
        # Totals are sums of the rows as displayed, so the numbers on screen always add up.
        value = _round(sum(h.value or 0 for h in holdings)) if price is not None else None
        invested = sum(h.invested for h in priced) if priced else None
        profit = sum(h.profit for h in priced if h.profit is not None) if priced and price is not None else None
        out.append(
            WatchItemOut(
                id=item.id,
                symbol=item.symbol,
                name=item.name,
                sectors=tags_for(item.symbol, info.sector if info else "", info.industry if info else ""),
                status="ready" if stats else "error" if item.symbol in failed else "loading",
                stats=stats,
                history=svc.with_latest(closes.get(item.symbol, []), info),
                holdings=holdings,
                shares=shares,
                value=value,
                invested=_round(invested),
                profit=_round(profit),
                profit_pct=_round(profit / invested * 100) if profit is not None and invested else None,
                holdings_without_cost=len(holdings) - len(priced),
            )
        )
    return out


def _refresh_followed(db: Session, symbols: list[str]) -> None:
    """Queue a background refresh for followed stocks whose prices are old, missing or too short."""
    infos = {i.symbol: i for i in db.scalars(select(StockInfo).where(StockInfo.symbol.in_(symbols)))}
    stale = [s for s in symbols if svc.is_stale(infos.get(s), svc.WATCH_TTL, svc.LONG_YEARS)]
    svc.refresher.enqueue([s for s in stale if infos.get(s) is None], with_info=True, years=svc.LONG_YEARS)
    svc.refresher.enqueue([s for s in stale if infos.get(s) is not None], years=svc.LONG_YEARS)


@router.get("/watchlist", response_model=WatchlistOut)
def watchlist(db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    _seed_starter_stocks(db, user.id)
    items = db.scalars(select(WatchItem).where(WatchItem.user_id == user.id).order_by(WatchItem.id)).all()
    _refresh_followed(db, [i.symbol for i in items])
    out = _watch_items_out(db, list(items))
    invested = sum(i.invested for i in out if i.invested is not None) if any(i.invested is not None for i in out) else None
    profit = sum(i.profit for i in out if i.profit is not None) if any(i.profit is not None for i in out) else None
    return WatchlistOut(
        items=out,
        total_value=round(sum(i.value or 0 for i in out), 2),
        total_invested=_round(invested),
        total_profit=_round(profit),
        total_profit_pct=_round(profit / invested * 100) if profit is not None and invested else None,
        as_of=max((i.stats.as_of for i in out if i.stats and i.stats.as_of), default=None),
        loading=any(i.status == "loading" for i in out),
    )


def _get_item(db: Session, item_id: int, user_id: str) -> WatchItem:
    item = db.get(WatchItem, item_id)
    if item is None or item.user_id != user_id:
        raise HTTPException(status_code=404, detail="Stock not found")
    return item


def _get_holding(db: Session, holding_id: int, user_id: str) -> Holding:
    holding = db.get(Holding, holding_id)
    if holding is None or holding.user_id != user_id:
        raise HTTPException(status_code=404, detail="Holding not found")
    return holding


@router.post("/watchlist", response_model=WatchItemOut, status_code=status.HTTP_201_CREATED)
def add_stock(payload: WatchAdd, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    symbol = payload.symbol.upper()
    if db.scalar(select(WatchItem).where(WatchItem.user_id == user.id, WatchItem.symbol == symbol)):
        raise HTTPException(status_code=409, detail=f"You already follow {symbol}")
    try:
        facts = svc.market_client().info(symbol)
    except MarketDataError as exc:
        raise HTTPException(status_code=502, detail="Couldn't reach the market data services to check that symbol. Try again.") from exc
    if facts is None:
        raise HTTPException(status_code=404, detail=f"No stock found with the symbol {symbol}")
    if not facts["is_nasdaq"]:
        raise HTTPException(status_code=400, detail=f"{symbol} trades on {facts['exchange'] or 'another exchange'}, not NASDAQ")

    item = WatchItem(user_id=user.id, symbol=symbol, name=facts["name"] or symbol)
    db.add(item)
    db.flush()
    if payload.shares > 0:
        db.add(Holding(user_id=user.id, watch_item_id=item.id, shares=payload.shares, invested=payload.invested))
    svc.remember_info(db, symbol, facts)  # also commits the new item
    svc.refresher.enqueue([symbol], years=svc.LONG_YEARS)
    return _watch_items_out(db, [item])[0]


@router.delete("/watchlist/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_stock(item_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    """Stop following a stock; the shares entered for it go with it."""
    item = _get_item(db, item_id, user.id)
    db.execute(delete(Holding).where(Holding.watch_item_id == item.id))
    db.delete(item)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/watchlist/{item_id}/holdings", response_model=WatchItemOut, status_code=status.HTTP_201_CREATED)
def add_holding(
    item_id: int, payload: HoldingIn, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    item = _get_item(db, item_id, user.id)
    db.add(Holding(user_id=user.id, watch_item_id=item.id, shares=payload.shares, invested=payload.invested))
    db.commit()
    return _watch_items_out(db, [item])[0]


@router.put("/holdings/{holding_id}", response_model=WatchItemOut)
def update_holding(
    holding_id: int, payload: HoldingIn, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    holding = _get_holding(db, holding_id, user.id)
    holding.shares = payload.shares
    holding.invested = payload.invested
    db.commit()
    return _watch_items_out(db, [db.get(WatchItem, holding.watch_item_id)])[0]


@router.delete("/holdings/{holding_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_holding(holding_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    db.delete(_get_holding(db, holding_id, user.id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/refresh", status_code=status.HTTP_202_ACCEPTED)
def refresh_now(db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    """Re-fetch the stocks you follow right now (instead of waiting for the 15-minute cache)."""
    svc.refresher.forgive()
    symbols = list(db.scalars(select(WatchItem.symbol).where(WatchItem.user_id == user.id)))
    svc.refresher.enqueue(symbols, years=svc.LONG_YEARS)
    return {"queued": len(symbols)}


@router.get("/discover", response_model=DiscoverOut)
def discover(
    min_market_cap: float | None = Query(None, ge=0, description="Only companies worth at least this (USD)"),
    max_market_cap: float | None = Query(None, ge=0, description="Only companies worth at most this (USD)"),
    sectors: list[str] = Query(default=[], description="Only companies in ANY of these groups (repeat the parameter)"),
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    years: int = Query(1, ge=1, le=svc.LONG_YEARS, description="Look at the low and high of this many years"),
    universe: Literal["nasdaq100", "nasdaq1b"] = Query("nasdaq100", description="The NASDAQ-100, or every NASDAQ company worth $1B or more"),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(current_user),
):
    """The NASDAQ-100 (or all NASDAQ companies worth $1B+), closest to its 1-year (or 2-5 year) low first, one page at a time (your followed ones included)."""
    unknown = [s for s in sectors if s not in THEMES]
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown sector: {', '.join(unknown)}")
    svc.loader_for(universe).request()  # in the background: NASDAQ being slow must not stop the page
    members = list(db.scalars(select(StockInfo).where(svc.universe_column(universe).is_(True))))
    svc.refresher.enqueue(
        [i.symbol for i in members if svc.is_stale(i, svc.UNIVERSE_TTL, svc.LONG_YEARS)], years=svc.LONG_YEARS
    )
    db.expire_all()

    followed = {
        symbol: item_id
        for symbol, item_id in db.execute(
            select(WatchItem.symbol, WatchItem.id).where(WatchItem.user_id == user.id)
        )
    }
    ranked, total, counts = svc.near_low_ranking(db, min_market_cap, sectors, page, page_size, years, universe, max_market_cap)
    closes = svc.closes_for(db, [r.symbol for r in ranked])
    loaded, universe_total = svc.universe_progress(db, years, universe)
    first_rank = (page - 1) * page_size
    items = [
        DiscoverItemOut(
            rank=first_rank + n,
            symbol=r.symbol,
            name=r.name,
            sectors=svc.sectors_of(r),
            market_cap=r.market_cap,
            stats=_stats_out(r) if years == 1 else StockStatsOut(**svc.window_stats(closes[r.symbol], r, years)),
            spark=svc.downsample([c for _, c in svc.last_year(svc.with_latest(closes[r.symbol], r), years)]),
            followed=r.symbol in followed,
            watch_id=followed.get(r.symbol),
        )
        for n, r in enumerate(ranked, start=1)
    ]
    return DiscoverOut(
        items=items,
        available_sectors=[SectorCount(name=t, count=counts[t]) for t in THEMES],
        total=total,
        page=page,
        page_size=page_size,
        universe_total=universe_total,
        loaded=loaded,
        loading=svc.refresher.busy([i.symbol for i in members]) or svc.loader_for(universe).busy() or (universe_total == 0),
        as_of=max((i.stats.as_of for i in items if i.stats.as_of), default=None),
        min_days=svc.MIN_DAYS_FOR_RANKING,
        years=years,
        progress=svc.download_progress(db, years, universe, loaded, universe_total),
    )


@router.post("/discover/retry", status_code=status.HTTP_202_ACCEPTED)
def discover_retry(universe: Literal["nasdaq100", "nasdaq1b"] = Query("nasdaq100"), db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    """Try again now: forget the waiting times after a failure and start the company list and prices again."""
    client = svc.market_client()
    if hasattr(client, "reset"):
        client.reset()
    svc.refresher.forgive()
    svc.clear_failures(universe)
    svc.loader_for(universe).retry_now()
    return {"ok": True}


@router.get("/search", response_model=list[SearchHitOut])
def search(q: str = Query(..., min_length=2, max_length=40), user: CurrentUser = Depends(current_user)):
    try:
        return svc.cached_search(q)
    except MarketDataError as exc:
        raise HTTPException(status_code=502, detail="Couldn't reach the market data services. Try again.") from exc
