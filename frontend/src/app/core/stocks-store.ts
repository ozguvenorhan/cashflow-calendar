import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, tap } from 'rxjs';

import { errorDetail } from './calendar-store';
import { CHART_YEARS, ChartYears, Discover, Universe, WatchItem, Watchlist } from './stock-models';
import { HoldingInput, SellInput, StocksApiService } from './stocks-api.service';

export const PAGE_SIZES = [10, 20, 50] as const;

/** State for the Stocks and Near 1-year low pages. */
@Injectable({ providedIn: 'root' })
export class StocksStore {
  private readonly api = inject(StocksApiService);

  readonly watchlist = signal<Watchlist | null>(null);
  readonly discover = signal<Discover | null>(null);
  readonly error = signal<string | null>(null);

  /** How many years the charts show (a preference kept on this computer; the stock cards and the near-low ranking share it). */
  readonly years = signal<ChartYears>(readYears());

  // The ranking page: filter and paging
  /** Which companies the ranking covers (each has its own page). */
  readonly universe = signal<Universe>('nasdaq100');
  /** Only list companies worth at least this much (USD); null = any company in the universe. */
  readonly minCap = signal<number | null>(100e9);
  /** Only list companies worth at most this much (USD); null = no maximum ($5B on the $1B+ page). */
  readonly maxCap = signal<number | null>(null);
  /** Sector groups to show (empty = all); a company is listed if it is in any of them. */
  readonly sectors = signal<readonly string[]>([]);
  readonly page = signal(1);
  readonly pageSize = signal<number>(PAGE_SIZES[0]);

  /** Followed stock closest to its 1-year low (only stocks with about a year of history count). */
  readonly closestToLow = computed(() => {
    const ready = (this.watchlist()?.items ?? []).filter((i) => i.stats && i.stats.days >= 200);
    return ready.sort((a, b) => a.stats!.position - b.stats!.position)[0] ?? null;
  });

  private timer: ReturnType<typeof setTimeout> | undefined;
  private watching = false;
  private ranking = false;

  /** A page that shows followed stocks is open: load them, and keep checking while prices arrive. */
  startWatchlist(): void {
    this.watching = true;
    this.loadWatchlist();
  }

  /** The ranking page is open (it also needs the watchlist, to show Follow / Unfollow). */
  startRanking(universe: Universe = 'nasdaq100'): void {
    if (universe !== this.universe()) {
      // each page starts from its own default filters
      this.universe.set(universe);
      this.minCap.set(universe === 'nasdaq1b' ? 1e9 : 100e9);
      this.maxCap.set(universe === 'nasdaq1b' ? 5e9 : null);
      this.sectors.set([]);
      this.page.set(1);
      this.discover.set(null);
    }
    this.ranking = true;
    this.startWatchlist();
    this.loadDiscover();
  }

  stop(): void {
    this.watching = this.ranking = false;
    clearTimeout(this.timer);
  }

  /** One range for every page that has one: the stock cards and the near-low ranking follow it together. */
  setYears(years: ChartYears): void {
    if (years === this.years()) return;
    this.years.set(years);
    if (this.ranking) {
      this.page.set(1);
      this.loadDiscover();
    }
    try {
      localStorage.setItem('stocks.years', String(years));
    } catch {
      // a preference only; fine without storage
    }
  }

  setMinCap(value: number | null): void {
    this.minCap.set(value);
    this.page.set(1);
    this.loadDiscover();
  }

  setMaxCap(value: number | null): void {
    this.maxCap.set(value);
    this.page.set(1);
    this.loadDiscover();
  }

  toggleSector(name: string): void {
    this.sectors.update((chosen) => (chosen.includes(name) ? chosen.filter((s) => s !== name) : [...chosen, name]));
    this.page.set(1);
    this.loadDiscover();
  }

  clearSectors(): void {
    this.sectors.set([]);
    this.page.set(1);
    this.loadDiscover();
  }

  setPageSize(size: number): void {
    this.pageSize.set(size);
    this.page.set(1);
    this.loadDiscover();
  }

  goToPage(page: number): void {
    this.page.set(Math.max(1, page));
    this.loadDiscover();
  }

  // ---- following ----

  follow(symbol: string): Observable<WatchItem> {
    return this.api.follow(symbol).pipe(tap(() => this.reloadAll()));
  }

  /** Follow from the dialog, with an optional first purchase. */
  followWith(symbol: string, holding: HoldingInput | null): Observable<WatchItem> {
    const request = holding ? this.api.followWithHolding(symbol, holding) : this.api.follow(symbol);
    return request.pipe(tap(() => this.reloadAll()));
  }

  unfollow(id: number): void {
    this.api.remove(id).subscribe({
      next: () => this.reloadAll(),
      error: (err) => this.fail('Could not stop following the stock', err),
    });
  }

  // ---- purchases ----

  addHolding(item: WatchItem, holding: HoldingInput): Observable<WatchItem> {
    return this.api.addHolding(item.id, holding).pipe(tap(() => this.loadWatchlist()));
  }

  updateHolding(holdingId: number, holding: HoldingInput): void {
    this.api.updateHolding(holdingId, holding).subscribe({
      next: () => this.loadWatchlist(),
      error: (err) => {
        this.fail('Could not save the purchase', err);
        this.loadWatchlist(); // put the old numbers back on screen
      },
    });
  }

  /** Sell a purchase: it leaves the card and goes to the Sales page. */
  sellHolding(holdingId: number, sale: SellInput): Observable<WatchItem> {
    return this.api.sellHolding(holdingId, sale).pipe(tap(() => this.loadWatchlist()));
  }

  removeHolding(holdingId: number): void {
    this.api.removeHolding(holdingId).subscribe({
      next: () => this.loadWatchlist(),
      error: (err) => this.fail('Could not remove the purchase', err),
    });
  }

  /** "Try again" on the progress banner. */
  retryDownload(): void {
    this.api.retryDownload(this.universe()).subscribe({
      next: () => setTimeout(() => this.loadDiscover(), 800),
      error: (err) => this.fail('Could not retry', err),
    });
  }

  refreshNow(): void {
    this.api.refresh().subscribe({
      next: () => setTimeout(() => this.reloadAll(), 1500),
      error: (err) => this.fail('Could not refresh prices', err),
    });
  }

  private reloadAll(): void {
    if (this.watching) this.loadWatchlist();
    if (this.ranking) this.loadDiscover();
  }

  private loadWatchlist(): void {
    this.api.getWatchlist().subscribe({
      next: (w) => {
        this.watchlist.set(w);
        this.error.set(null);
        this.schedule();
      },
      error: (err) => this.fail('Could not load your stocks', err),
    });
  }

  private loadDiscover(): void {
    this.api.getDiscover(this.minCap(), this.sectors(), this.page(), this.pageSize(), this.years(), this.universe(), this.maxCap()).subscribe({
      next: (d) => {
        this.discover.set(d);
        this.schedule();
      },
      error: (err) => this.fail('Could not load the market list', err),
    });
  }

  /** Prices are fetched in the background; check again soon while any are still missing. */
  private schedule(): void {
    clearTimeout(this.timer);
    const watchLoading = this.watching && !!this.watchlist()?.loading;
    const rankLoading = this.ranking && !!this.discover()?.loading;
    if (watchLoading || rankLoading) {
      this.timer = setTimeout(() => this.reloadAll(), watchLoading || rankLoading ? 2000 : 4000);
    }
  }

  private fail(message: string, err: unknown): void {
    console.error(message, err);
    this.error.set(`${message}: ${errorDetail(err)}`);
  }
}

function readYears(): ChartYears {
  try {
    const saved = Number(localStorage.getItem('stocks.years'));
    if ((CHART_YEARS as readonly number[]).includes(saved)) return saved as ChartYears;
  } catch {
    // no storage: use the default
  }
  return 1;
}
