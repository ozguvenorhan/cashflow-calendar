import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { errorDetail } from '../core/calendar-store';
import { formatDay, formatSignedPct, formatSignedUsd, formatUsd, formatUsdWhole } from '../core/stock-format';
import { Sale, Sales as SalesData } from '../core/stock-models';
import { StocksApiService } from '../core/stocks-api.service';
import { EditSaleDialog } from './edit-sale-dialog';
import { ThemeSwitch } from '../theme-switch/theme-switch';

/** Everything you sold: what you paid, what you got, and the profit. */
@Component({
  selector: 'app-sales',
  imports: [EditSaleDialog, RouterLink, ThemeSwitch],
  templateUrl: './sales.html',
  styleUrl: './sales.scss',
})
export class Sales implements OnInit {
  private readonly api = inject(StocksApiService);

  protected readonly data = signal<SalesData | null>(null);
  protected readonly error = signal<string | null>(null);
  /** The sale being edited in the popup. */
  protected readonly editing = signal<Sale | null>(null);
  /** Narrow the list to one stock (null = all). */
  protected readonly symbol = signal<string | null>(null);

  protected readonly symbols = computed(() => [...new Set((this.data()?.items ?? []).map((s) => s.symbol))].sort());

  protected readonly rows = computed(() => {
    const pick = this.symbol();
    return (this.data()?.items ?? []).filter((s) => !pick || s.symbol === pick);
  });

  /** Totals for the rows on screen (all of them, or one stock), from the same rounded figures shown in the table. */
  protected readonly totals = computed(() => {
    const rows = this.rows();
    const known = rows.filter((s) => s.invested !== null && s.profit !== null);
    const invested = known.reduce((sum, s) => sum + s.invested!, 0);
    const profit = Math.round(known.reduce((sum, s) => sum + s.profit!, 0) * 100) / 100;
    return {
      count: rows.length,
      proceeds: Math.round(known.reduce((sum, s) => sum + s.proceeds, 0) * 100) / 100,
      invested,
      profit: known.length ? profit : null,
      pct: known.length && invested > 0 ? (profit / invested) * 100 : null,
      withoutCost: rows.length - known.length,
    };
  });

  protected readonly usd = formatUsd;
  protected readonly usdWhole = formatUsdWhole;
  protected readonly day = formatDay;
  protected readonly signedUsd = formatSignedUsd;
  protected readonly signedPct = formatSignedPct;

  ngOnInit(): void {
    this.load();
  }

  protected trend(n: number): 'up' | 'down' | 'flat' {
    return n > 0.005 ? 'up' : n < -0.005 ? 'down' : 'flat';
  }

  protected arrow(n: number): string {
    return { up: '▲', down: '▼', flat: '▬' }[this.trend(n)];
  }

  protected held(days: number): string {
    if (days < 60) return `${days} ${days === 1 ? 'day' : 'days'}`;
    if (days < 730) return `${Math.round(days / 30.44)} months`;
    return `${(days / 365.25).toFixed(1)} years`;
  }

  protected saved(): void {
    this.editing.set(null);
    this.load();
  }

  protected remove(sale: Sale): void {
    if (!confirm(`Delete the record of selling ${sale.shares} ${sale.symbol} shares on ${formatDay(sale.sold_on)}?${sale.account_name ? ` The money it added to ${sale.account_name} is taken out again.` : ''} This can't be undone.`)) return;
    this.api.removeSale(sale.id).subscribe({
      next: () => this.load(),
      error: (err) => this.error.set(`Could not delete the sale: ${errorDetail(err)}`),
    });
  }

  private load(): void {
    this.api.getSales().subscribe({
      next: (d) => {
        this.data.set(d);
        this.error.set(null);
        if (this.symbol() && !d.items.some((s) => s.symbol === this.symbol())) this.symbol.set(null);
      },
      error: (err) => this.error.set(`Could not load your sales: ${errorDetail(err)}`),
    });
  }
}
