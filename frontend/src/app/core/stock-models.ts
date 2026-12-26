export interface StockStats {
  price: number;
  prev_close: number | null;
  change: number;
  change_pct: number;
  low: number;
  high: number;
  low_date: string | null;
  high_date: string | null;
  /** 0 = at the 1-year low, 1 = at the 1-year high. */
  position: number;
  above_low_pct: number;
  below_high_pct: number;
  first_day: string | null;
  /** Trading days of history behind the range (about 250 for a full year). */
  days: number;
  as_of: string | null;
}

export type StockStatus = 'ready' | 'loading' | 'error';

/** One purchase: shares, and the money put in for them (null if never entered). */
export interface Holding {
  id: number;
  /** The day it was added: the default purchase date when selling. */
  bought_on: string;
  shares: number;
  invested: number | null;
  value: number | null;
  profit: number | null;
  profit_pct: number | null;
}

export interface WatchItem {
  id: number;
  symbol: string;
  name: string;
  /** Groups like "AI" or "Chips"; a company can be in several. */
  sectors: string[];
  status: StockStatus;
  stats: StockStats | null;
  /** Up to five years of daily closes, oldest first. */
  history: [string, number][];
  holdings: Holding[];
  shares: number;
  value: number | null;
  invested: number | null;
  profit: number | null;
  profit_pct: number | null;
  /** Purchases with no 'money put in' yet; the profit leaves them out. */
  holdings_without_cost: number;
}

export interface Watchlist {
  items: WatchItem[];
  total_value: number;
  total_invested: number | null;
  total_profit: number | null;
  total_profit_pct: number | null;
  as_of: string | null;
  loading: boolean;
}

/** Which companies the near-low ranking covers. */
export type Universe = 'nasdaq100' | 'nasdaq1b';

export interface DiscoverItem {
  rank: number;
  symbol: string;
  name: string;
  sectors: string[];
  market_cap: number | null;
  stats: StockStats;
  spark: number[];
  followed: boolean;
  /** The id to stop following with, when followed. */
  watch_id: number | null;
}

export interface SectorCount {
  name: string;
  /** Companies in this group under the current size filter. */
  count: number;
}

/** Where the background download stands: getting the company list, downloading prices, stuck, or done. */
export interface DownloadProgress {
  stage: 'list' | 'prices' | 'stalled' | 'done';
  message: string;
  /** Why it is stuck, in the market data service's own words. */
  detail: string | null;
  pending: number;
  failed: number;
  source: string | null;
  /** Seconds until the next automatic try of the company list. */
  retry_in: number;
}

export interface Discover {
  items: DiscoverItem[];
  available_sectors: SectorCount[];
  /** Companies matching the filters, across all pages. */
  total: number;
  page: number;
  page_size: number;
  universe_total: number;
  loaded: number;
  loading: boolean;
  as_of: string | null;
  min_days: number;
  /** The range (in years) the ranking looked at. */
  years: number;
  progress: DownloadProgress | null;
}

export interface SearchHit {
  symbol: string;
  name: string;
}

/** A year of trading days; fewer than this and the "1-year" range is really "since listing". */
export const FULL_YEAR_DAYS = 200;

export const CHART_YEARS = [1, 2, 3, 4, 5] as const;
export type ChartYears = (typeof CHART_YEARS)[number];

/** A sold purchase. */
export interface Sale {
  id: number;
  symbol: string;
  name: string;
  shares: number;
  invested: number | null;
  /** Money received. */
  proceeds: number;
  /** proceeds - invested; null when the cost was never entered. */
  profit: number | null;
  profit_pct: number | null;
  purchased_on: string;
  sold_on: string;
  days_held: number;
  /** The account the money was paid into (null = not linked). */
  account_id: number | null;
  account_name: string | null;
}

export interface Sales {
  items: Sale[];
  total_invested: number | null;
  total_proceeds: number | null;
  total_profit: number | null;
  total_profit_pct: number | null;
  sales_without_cost: number;
}
