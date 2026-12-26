from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from .crypto import EncryptedDecimal
from .database import Base


class User(Base):
    """A signed-in person. `id` is the Entra ID object id (or 'local' when sign-in is off)."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    # The starter watchlist is added once, so removing a stock doesn't bring it back.
    watchlist_seeded: Mapped[bool] = mapped_column(Boolean, default=False)
    # Colour theme chosen in the app: "auto" (follow the system), "light" or "dark".
    theme: Mapped[str] = mapped_column(String(10), default="auto")


class Event(Base):
    """A planned item spanning one or more days, optionally with times."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date, index=True)
    all_day: Mapped[bool] = mapped_column(Boolean, default=True)
    start_time: Mapped[str | None] = mapped_column(String(5), nullable=True)  # "HH:MM"
    end_time: Mapped[str | None] = mapped_column(String(5), nullable=True)
    color: Mapped[str] = mapped_column(String(7), default="#3b82f6")
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    # "reminder" (just a note on the calendar) or "action" (can be ticked off as done).
    kind: Mapped[str] = mapped_column(String(10), default="reminder")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Account(Base):
    """A money account: the main budget, or savings / investment accounts."""

    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20), default="budget")  # budget | savings | investment
    # Balance at the start of opening_date; flows before that day are ignored for this account.
    opening_balance: Mapped[Decimal] = mapped_column(EncryptedDecimal, default=Decimal("0"))
    opening_date: Mapped[date] = mapped_column(Date)
    color: Mapped[str] = mapped_column(String(7), default="#2563eb")
    # Common account: every registered user sees it and can add, change and remove its flows.
    # Private account: only user_id sees it. user_id is the creator either way.
    shared: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class CashFlow(Base):
    """A one-off or recurring income, expense, or transfer between accounts."""

    __tablename__ = "cash_flows"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(10))  # income | expense | transfer
    amount: Mapped[Decimal] = mapped_column(EncryptedDecimal)
    # income: account receiving; expense: account paying; transfer: source account
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    to_account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    recurrence: Mapped[str] = mapped_column(String(10), default="once")  # once|daily|weekly|monthly|yearly
    interval: Mapped[int] = mapped_column(Integer, default=1)
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    color: Mapped[str] = mapped_column(String(7), default="#10b981")
    # Optional extra colour: shows a dot on the calendar days this item falls on ("" = none).
    marker_color: Mapped[str] = mapped_column(String(7), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class StockInfo(Base):
    """A NASDAQ stock and the figures worked out from its last year of closing prices.

    Shared by everyone (market data isn't personal); who follows what lives in WatchItem.
    """

    __tablename__ = "stock_info"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    exchange: Mapped[str] = mapped_column(String(20), default="")
    is_nasdaq100: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # Listed on NASDAQ with a market cap of $1B or more (the "NASDAQ $1B+" ranking page).
    is_broad: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    market_cap: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Worked out from the stored closes whenever prices are refreshed.
    last_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    prev_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    low: Mapped[float | None] = mapped_column(Float, nullable=True)
    high: Mapped[float | None] = mapped_column(Float, nullable=True)
    low_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    high_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    first_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    n_days: Mapped[int] = mapped_column(Integer, default=0)
    as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    # NASDAQ's own labels; only fetched for stocks that aren't in sectors.CURATED.
    sector: Mapped[str] = mapped_column(String(80), default="")
    industry: Mapped[str] = mapped_column(String(160), default="")
    # Latest traded price, kept up to date by one background poller for everybody (not per user).
    # live_date is the market day (New York) the price belongs to.
    live_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    live_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    live_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # How many years of closes are stored (the figures above always use the last year).
    history_years: Mapped[int] = mapped_column(Integer, default=1)
    # the last failed download of this stock (cleared by a good one); survives restarts
    fetch_failed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fetch_error: Mapped[str] = mapped_column(String(200), default="", server_default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FetchState(Base):
    """What the background downloads last reported (an error, say), kept so the page still
    shows it after the user leaves and comes back, or the server restarts."""

    __tablename__ = "fetch_state"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(String(500), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class JobRun(Base):
    """When a recurring background job last tried to run and last succeeded.

    Kept in the database (not memory) so a server that was switched off knows on start-up
    which runs it missed.
    """

    __tablename__ = "job_runs"

    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_status: Mapped[str] = mapped_column(String(300), default="")


class StockPrice(Base):
    """One daily closing price."""

    __tablename__ = "stock_prices"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    close: Mapped[Decimal] = mapped_column(Numeric(14, 4))


class WatchItem(Base):
    """A stock someone follows, and how many shares of it they own (0 if none)."""

    __tablename__ = "watch_items"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_watch_user_symbol"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Holding(Base):
    """One purchase of a followed stock: how many shares, and the money put in for them."""

    __tablename__ = "holdings"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    watch_item_id: Mapped[int] = mapped_column(ForeignKey("watch_items.id", ondelete="CASCADE"), index=True)
    shares: Mapped[Decimal] = mapped_column(EncryptedDecimal)
    # Total paid for these shares in USD; unknown (None) for holdings entered before this existed.
    invested: Mapped[Decimal | None] = mapped_column(EncryptedDecimal, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SoldHolding(Base):
    """A purchase that has been sold: what was bought, what it was sold for, and when.

    Keeps its own symbol and name so the record survives unfollowing the stock.
    """

    __tablename__ = "sold_holdings"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200), default="")
    shares: Mapped[Decimal] = mapped_column(EncryptedDecimal)
    # Money paid for the shares; unknown (None) if it was never entered.
    invested: Mapped[Decimal | None] = mapped_column(EncryptedDecimal, nullable=True)
    # Money received for the shares when they were sold.
    proceeds: Mapped[Decimal] = mapped_column(EncryptedDecimal)
    purchased_on: Mapped[date] = mapped_column(Date)
    sold_on: Mapped[date] = mapped_column(Date, index=True)
    # The account the money was paid into, and the one-off income item that did it (None = not linked).
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cash_flow_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
