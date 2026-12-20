import { ThemeSwitch } from '../theme-switch/theme-switch';
import { Component, OnDestroy, OnInit, computed, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';

import { errorDetail } from '../core/calendar-store';
import { CHART_YEARS, ChartYears, DiscoverItem, Universe } from '../core/stock-models';
import { formatCap, formatDay, formatPct, formatSignedPct, formatUsd } from '../core/stock-format';
import { PAGE_SIZES, StocksStore } from '../core/stocks-store';
import { RangeMeter } from '../stocks/range-meter';
import { Sparkline } from '../stocks/sparkline';

interface CapOption {
  label: string;
  value: number | null;
}

/** The NASDAQ-100 (or every NASDAQ company worth $1B+, on its own page), ranked by how close each price is to its low of the chosen range, a page at a time. */
@Component({
  selector: 'app-near-lows',
  imports: [RangeMeter, Sparkline, ThemeSwitch],
  templateUrl: './near-lows.html',
  styleUrl: './near-lows.scss',
})
export class NearLows implements OnInit, OnDestroy {
  protected readonly store = inject(StocksStore);

  protected readonly pageSizes = PAGE_SIZES;
  protected readonly yearOptions = CHART_YEARS;
  protected readonly universe: Universe =
    inject(ActivatedRoute).snapshot.data['universe'] === 'nasdaq1b' ? 'nasdaq1b' : 'nasdaq100';
  protected readonly broad = this.universe === 'nasdaq1b';
  protected readonly universeName = this.broad ? 'NASDAQ companies worth $1B or more' : 'NASDAQ-100';
  protected readonly minOptions: CapOption[] = this.broad
    ? [
        { label: '$1B or more', value: 1e9 },
        { label: '$5B or more', value: 5e9 },
        { label: '$10B or more', value: 10e9 },
        { label: '$50B or more', value: 50e9 },
        { label: '$100B or more', value: 100e9 },
      ]
    : [
        { label: 'Any size', value: null },
        { label: '$50B or more', value: 50e9 },
        { label: '$100B or more', value: 100e9 },
        { label: '$500B or more', value: 500e9 },
        { label: '$1T or more', value: 1e12 },
      ];

  protected readonly maxOptions: CapOption[] = [
    { label: 'No maximum', value: null },
    { label: '$5B', value: 5e9 },
    { label: '$10B', value: 10e9 },
    { label: '$50B', value: 50e9 },
    { label: '$100B', value: 100e9 },
    { label: '$500B', value: 500e9 },
    { label: '$1T', value: 1e12 },
  ];

  /** Symbols whose follow / unfollow request is in flight, so a double click can't send it twice. */
  protected readonly busy = signal<ReadonlySet<string>>(new Set());

  protected readonly usd = formatUsd;
  protected readonly cap = formatCap;
  protected readonly day = formatDay;

  /** The sector buttons: groups with companies under the current size filter, plus any already chosen. */
  protected readonly sectorChips = computed(() => {
    const chosen = new Set(this.store.sectors());
    return (this.store.discover()?.available_sectors ?? []).filter((s) => s.count > 0 || chosen.has(s.name));
  });

  /** "1-year", "3-year": the range the ranking looks at. */
  protected readonly rangeName = computed(() => `${this.store.years()}-year`);

  protected setYears(years: ChartYears): void {
    this.store.setYears(years);
  }

  protected isChosen(name: string): boolean {
    return this.store.sectors().includes(name);
  }

  protected readonly pages = computed(() => {
    const d = this.store.discover();
    return d ? Math.max(1, Math.ceil(d.total / d.page_size)) : 1;
  });

  /** "11–20 of 63". */
  protected readonly showing = computed(() => {
    const d = this.store.discover();
    if (!d || !d.items.length) return '';
    const first = (d.page - 1) * d.page_size + 1;
    return `${first}–${first + d.items.length - 1} of ${d.total}`;
  });

  ngOnInit(): void {
    this.store.startRanking(this.universe);
  }

  ngOnDestroy(): void {
    this.store.stop();
  }

  /** "45 seconds", "9 minutes". */
  protected retryText(seconds: number): string {
    return seconds < 90 ? `${seconds} seconds` : `${Math.round(seconds / 60)} minutes`;
  }

  protected pct(n: number, digits = 1): string {
    return formatPct(n, digits);
  }

  protected signedPct(n: number, digits = 1): string {
    return formatSignedPct(n, digits);
  }

  /** "up" / "down" / "flat", for colour AND an arrow, never colour alone. */
  protected trend(n: number): 'up' | 'down' | 'flat' {
    return n > 0.005 ? 'up' : n < -0.005 ? 'down' : 'flat';
  }

  protected arrow(n: number): string {
    return { up: '▲', down: '▼', flat: '▬' }[this.trend(n)];
  }

  protected onCap(raw: string): void {
    this.store.setMinCap(raw === '' ? null : Number(raw));
  }

  protected onMaxCap(raw: string): void {
    this.store.setMaxCap(raw === '' ? null : Number(raw));
  }

  protected onPageSize(raw: string): void {
    this.store.setPageSize(Number(raw));
  }

  protected toggleFollow(row: DiscoverItem): void {
    if (this.busy().has(row.symbol)) return;
    if (row.followed && row.watch_id !== null) {
      const purchases = this.store.watchlist()?.items.find((i) => i.id === row.watch_id)?.holdings.length ?? 0;
      const extra = purchases
        ? ` The ${purchases === 1 ? 'purchase' : purchases + ' purchases'} you entered for it will be deleted too.`
        : '';
      if (!confirm(`Stop following ${row.name}?${extra}`)) return;
      this.store.unfollow(row.watch_id);
      return;
    }
    this.setBusy(row.symbol, true);
    this.store.follow(row.symbol).subscribe({
      next: () => this.setBusy(row.symbol, false),
      error: (err) => {
        this.setBusy(row.symbol, false);
        this.store.error.set(`Could not follow ${row.name}: ${errorDetail(err)}`);
      },
    });
  }

  private setBusy(symbol: string, on: boolean): void {
    this.busy.update((set) => {
      const next = new Set(set);
      if (on) next.add(symbol);
      else next.delete(symbol);
      return next;
    });
  }
}
