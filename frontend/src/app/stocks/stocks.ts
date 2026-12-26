import { ThemeSwitch } from '../theme-switch/theme-switch';
import { Component, OnDestroy, OnInit, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { CHART_YEARS, ChartYears, Holding, StockStats, WatchItem } from '../core/stock-models';
import {
  formatDay,
  formatPct,
  formatSignedPct,
  formatSignedUsd,
  formatUsd,
  formatUsdWhole,
} from '../core/stock-format';
import { Point, RangeStats, rangeStats, reachesBack, sliceYears } from '../core/stock-range';
import { StocksStore } from '../core/stocks-store';
import { errorDetail } from '../core/calendar-store';
import { AddStockDialog } from './add-stock-dialog';
import { SellDialog } from './sell-dialog';
import { PriceChart } from './price-chart';
import { RangeMeter } from './range-meter';

/** What a card shows for the chosen number of years. */
interface ItemView {
  points: Point[];
  range: RangeStats | null;
  /** The prices don't reach back to the start of the window (a recent listing). */
  short: boolean;
}

interface Draft {
  shares: string;
  invested: string;
}

@Component({
  selector: 'app-stocks',
  imports: [AddStockDialog, SellDialog, PriceChart, RangeMeter, RouterLink, ThemeSwitch],
  templateUrl: './stocks.html',
  styleUrl: './stocks.scss',
})
export class Stocks implements OnInit, OnDestroy {
  protected readonly store = inject(StocksStore);

  protected readonly adding = signal(false);
  /** The purchase being sold in the popup. */
  protected readonly selling = signal<{ item: WatchItem; holding: Holding } | null>(null);
  /** Cards currently showing their table view instead of the chart. */
  protected readonly tables = signal<ReadonlySet<number>>(new Set());
  /** A purchase being typed in, per card, before it is saved. */
  protected readonly drafts = signal<Readonly<Record<number, Draft>>>({});
  protected readonly draftErrors = signal<Readonly<Record<number, string>>>({});

  protected readonly yearOptions = CHART_YEARS;

  protected readonly usd = formatUsd;
  protected readonly usdWhole = formatUsdWhole;
  protected readonly day = formatDay;

  /** Per card: the chart window and the range figures for it, recomputed only when the data or range changes. */
  protected readonly views = computed(() => {
    const years = this.store.years();
    const views = new Map<number, ItemView>();
    for (const item of this.store.watchlist()?.items ?? []) {
      const points = sliceYears(item.history, years);
      views.set(item.id, { points, range: rangeStats(points), short: !reachesBack(item.history, years) });
    }
    return views;
  });

  ngOnInit(): void {
    this.store.startWatchlist();
  }

  ngOnDestroy(): void {
    this.store.stop();
  }

  protected pct(n: number, digits = 1): string {
    return formatPct(n, digits);
  }

  protected signedPct(n: number, digits = 1): string {
    return formatSignedPct(n, digits);
  }

  protected signedUsd(n: number): string {
    return formatSignedUsd(n);
  }

  /** "up" / "down" / "flat", for colour AND an arrow, never colour alone. */
  protected trend(n: number): 'up' | 'down' | 'flat' {
    return n > 0.005 ? 'up' : n < -0.005 ? 'down' : 'flat';
  }

  protected arrow(n: number): string {
    return { up: '▲', down: '▼', flat: '▬' }[this.trend(n)];
  }

  /** Plain-words band for where the price sits in its range. */
  protected band(position: number): string {
    return position <= 0.2 ? 'Near its low' : position >= 0.8 ? 'Near its high' : 'Mid-range';
  }

  protected rangeTitle(view: ItemView): string {
    if (view.short && view.range) return `Range since ${formatDay(view.range.firstDay)}`;
    return `${this.store.years()}-year range`;
  }

  protected yearLabel(years: number): string {
    return `${years}Y`;
  }

  protected toggleTable(item: WatchItem): void {
    this.tables.update((set) => {
      const next = new Set(set);
      if (!next.delete(item.id)) next.add(item.id);
      return next;
    });
  }

  /** Newest first, with each day's change, for the chart's table view. */
  protected rows(points: Point[]): { date: string; close: number; change: number | null }[] {
    return points
      .map(([date, close], i) => ({ date, close, change: i ? (close / points[i - 1][1] - 1) * 100 : null }))
      .reverse();
  }

  // ---- purchases ----

  protected openDraft(item: WatchItem): void {
    this.drafts.update((d) => ({ ...d, [item.id]: d[item.id] ?? { shares: '', invested: '' } }));
  }

  protected closeDraft(item: WatchItem): void {
    this.drafts.update(({ [item.id]: _gone, ...rest }) => rest);
    this.draftErrors.update(({ [item.id]: _gone, ...rest }) => rest);
  }

  protected typeDraft(item: WatchItem, field: keyof Draft, value: string): void {
    this.drafts.update((d) => ({ ...d, [item.id]: { ...(d[item.id] ?? { shares: '', invested: '' }), [field]: value } }));
  }

  protected addDraft(item: WatchItem): void {
    const draft = this.drafts()[item.id];
    const shares = Number(draft?.shares);
    const invested = draft?.invested.trim() ? Number(draft.invested) : null;
    const problem = this.check(draft?.shares ?? '', shares, invested);
    if (problem) {
      this.draftErrors.update((e) => ({ ...e, [item.id]: problem }));
      return;
    }
    this.store.addHolding(item, { shares, invested }).subscribe({
      next: () => this.closeDraft(item),
      error: (err) => this.draftErrors.update((e) => ({ ...e, [item.id]: errorDetail(err) })),
    });
  }

  /** Save an edited purchase when either box changes. */
  protected saveHolding(h: Holding, shares: HTMLInputElement, invested: HTMLInputElement): void {
    const newShares = Number(shares.value);
    const newInvested = invested.value.trim() === '' ? null : Number(invested.value);
    if (this.check(shares.value, newShares, newInvested)) {
      shares.value = String(h.shares); // not valid: put the old numbers back
      invested.value = h.invested === null ? '' : String(h.invested);
      return;
    }
    if (newShares !== h.shares || newInvested !== h.invested) {
      this.store.updateHolding(h.id, { shares: newShares, invested: newInvested });
    }
  }

  protected removeHolding(item: WatchItem, h: Holding): void {
    if (confirm(`Remove this purchase of ${h.shares} ${item.symbol} shares?`)) this.store.removeHolding(h.id);
  }

  protected unfollow(item: WatchItem): void {
    const n = item.holdings.length;
    const extra = n ? ` The ${n === 1 ? 'purchase' : n + ' purchases'} you entered for it will be deleted too.` : '';
    if (confirm(`Stop following ${item.name}?${extra}`)) this.store.unfollow(item.id);
  }

  private check(sharesText: string, shares: number, invested: number | null): string | null {
    if (sharesText.trim() === '' || !Number.isFinite(shares) || shares <= 0) return 'Enter how many shares (more than 0).';
    if (invested !== null && (!Number.isFinite(invested) || invested < 0)) return 'Money put in must be 0 or more.';
    return null;
  }

  protected statsOf(item: WatchItem): StockStats | null {
    return item.stats;
  }

  protected viewOf(item: WatchItem): ItemView | undefined {
    return this.views().get(item.id);
  }

  protected setYears(years: ChartYears): void {
    this.store.setYears(years);
  }
}
