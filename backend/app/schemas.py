from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"
COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"


class SettingsOut(BaseModel):
    theme: Literal["auto", "light", "dark"]


class SettingsIn(BaseModel):
    theme: Literal["auto", "light", "dark"]


class EventBase(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    start_date: date
    end_date: date
    all_day: bool = True
    start_time: str | None = Field(default=None, pattern=TIME_PATTERN)
    end_time: str | None = Field(default=None, pattern=TIME_PATTERN)
    color: str = Field(default="#3b82f6", pattern=COLOR_PATTERN)
    completed: bool = False
    kind: Literal["reminder", "action"] = "reminder"

    @model_validator(mode="after")
    def check_range(self):
        if self.kind == "reminder":
            self.completed = False
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if self.all_day:
            self.start_time = None
            self.end_time = None
        return self


class EventCreate(EventBase):
    pass


class EventUpdate(EventBase):
    pass


class EventOut(EventBase):
    model_config = ConfigDict(from_attributes=True)

    id: int


AccountKind = Literal["budget", "savings", "investment"]
FlowKind = Literal["income", "expense", "transfer"]
Recurrence = Literal["once", "daily", "weekly", "monthly", "yearly"]


class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: AccountKind = "budget"
    opening_balance: Decimal = Field(default=Decimal("0"), max_digits=14, decimal_places=2)
    opening_date: date
    color: str = Field(default="#2563eb", pattern=COLOR_PATTERN)
    shared: bool = False  # True = common: visible to every registered user


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    kind: AccountKind
    opening_balance: float
    opening_date: date
    color: str
    shared: bool
    owned: bool = True  # created by the caller (only they can share a private account)


class CashFlowIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    kind: FlowKind
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    account_id: int
    to_account_id: int | None = None
    recurrence: Recurrence = "once"
    interval: int = Field(default=1, ge=1, le=366)
    start_date: date
    end_date: date | None = None
    color: str = Field(default="#10b981", pattern=COLOR_PATTERN)
    marker_color: str = Field(default="", pattern=r"^(#[0-9a-fA-F]{6})?$")
    note: str = ""

    @model_validator(mode="after")
    def check(self):
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if self.kind == "transfer":
            if self.to_account_id is None:
                raise ValueError("A transfer needs a destination account")
            if self.to_account_id == self.account_id:
                raise ValueError("A transfer needs two different accounts")
        else:
            self.to_account_id = None
        if self.recurrence == "once":
            self.interval = 1
            self.end_date = None
        return self


class CashFlowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    kind: FlowKind
    amount: float
    account_id: int
    to_account_id: int | None
    recurrence: Recurrence
    interval: int
    start_date: date
    end_date: date | None
    color: str
    marker_color: str
    note: str


class CashItemOut(BaseModel):
    flow_id: int
    name: str
    kind: FlowKind
    amount: float
    account_id: int
    to_account_id: int | None
    color: str
    marker_color: str


class CashDayOut(BaseModel):
    date: date
    balances: dict[str, float | None]
    deltas: dict[str, float]
    items: list[CashItemOut]


# ---- stocks -------------------------------------------------------------------------------

class StockStatsOut(BaseModel):
    price: float
    prev_close: float | None
    change: float
    change_pct: float
    low: float
    high: float
    low_date: date | None
    high_date: date | None
    position: float  # 0 = at the 1-year low, 1 = at the 1-year high
    above_low_pct: float
    below_high_pct: float
    first_day: date | None
    days: int
    as_of: date | None


class HoldingIn(BaseModel):
    shares: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    # Total money paid for these shares (USD); optional, but needed to see a profit.
    invested: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class HoldingOut(BaseModel):
    id: int
    bought_on: date  # the day it was added (the default purchase date when selling)
    shares: float
    invested: float | None
    value: float | None  # what these shares are worth now
    profit: float | None  # value - invested (None until the money put in is known)
    profit_pct: float | None


class SellIn(BaseModel):
    """Selling one purchase: the purchase is confirmed (date and cost can be corrected), then the sale."""

    purchased_on: date
    sold_on: date
    invested: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    proceeds: Decimal = Field(ge=0, max_digits=14, decimal_places=2)  # money received
    # Pay the money into this account (adds a one-off income item on the sell date); None = don't.
    account_id: int | None = None


class SaleIn(SellIn):
    """Correcting a recorded sale: everything in a sale, plus the number of shares."""

    shares: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class SaleOut(BaseModel):
    id: int
    symbol: str
    name: str
    shares: float
    invested: float | None
    proceeds: float
    profit: float | None  # proceeds - invested (None when the cost was never entered)
    profit_pct: float | None
    purchased_on: date
    sold_on: date
    days_held: int
    account_id: int | None  # the account the money went into
    account_name: str | None


class SalesOut(BaseModel):
    items: list[SaleOut]  # newest sale first
    total_invested: float | None  # over the sales where the cost is known
    total_proceeds: float | None  # over those same sales
    total_profit: float | None
    total_profit_pct: float | None
    sales_without_cost: int


class WatchItemOut(BaseModel):
    id: int
    symbol: str
    name: str
    sectors: list[str]  # groups like "AI" or "Chips" (a company can be in several)
    status: Literal["ready", "loading", "error"]
    stats: StockStatsOut | None
    # Up to five years of daily closes, oldest first; the page picks how much to draw.
    history: list[tuple[date, float]]
    holdings: list[HoldingOut]
    shares: float  # all holdings together
    value: float | None
    invested: float | None  # money put in, over the holdings where it is known
    profit: float | None  # over those same holdings
    profit_pct: float | None
    holdings_without_cost: int  # holdings with no 'money put in' yet (left out of the profit)


class WatchlistOut(BaseModel):
    items: list[WatchItemOut]
    total_value: float
    total_invested: float | None
    total_profit: float | None
    total_profit_pct: float | None
    as_of: date | None
    loading: bool


class DiscoverItemOut(BaseModel):
    rank: int
    symbol: str
    name: str
    sectors: list[str]
    market_cap: float | None
    stats: StockStatsOut
    spark: list[float]
    followed: bool
    watch_id: int | None  # to stop following


class SectorCount(BaseModel):
    name: str
    count: int  # companies in this group under the current size filter


class ProgressOut(BaseModel):
    stage: Literal["list", "prices", "stalled", "done"]
    message: str
    detail: str | None = None  # why it is stuck (the market data service's own error)
    pending: int = 0  # downloads waiting or running
    failed: int = 0  # companies that couldn't be fetched recently
    source: str | None = None  # which service the prices came from
    retry_in: int = 0  # seconds until the next automatic try of the company list


class DiscoverOut(BaseModel):
    items: list[DiscoverItemOut]
    available_sectors: list[SectorCount]
    total: int  # companies matching the filters, across all pages
    page: int
    page_size: int
    universe_total: int
    loaded: int
    loading: bool
    as_of: date | None
    min_days: int
    years: int = 1
    progress: ProgressOut | None = None


SYMBOL_PATTERN = r"^[A-Za-z0-9.\-]{1,10}$"


class WatchAdd(BaseModel):
    symbol: str = Field(pattern=SYMBOL_PATTERN)
    # Optional first purchase
    shares: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    invested: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class SearchHitOut(BaseModel):
    symbol: str
    name: str
