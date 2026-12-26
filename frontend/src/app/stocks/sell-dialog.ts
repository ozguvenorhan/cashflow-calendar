import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { CalendarApiService } from '../core/calendar-api.service';
import { Account } from '../core/models';
import { errorDetail } from '../core/calendar-store';
import { todayIso } from '../core/date-utils';
import { formatSignedPct, formatSignedUsd, formatUsd } from '../core/stock-format';
import { Holding, WatchItem } from '../core/stock-models';
import { StocksStore } from '../core/stocks-store';

/** Sell one purchase: confirm when it was bought and for how much, then when it was sold and for how much. */
@Component({
  selector: 'app-sell-dialog',
  imports: [FormsModule],
  templateUrl: './sell-dialog.html',
  styleUrl: './sell-dialog.scss',
  host: { '(document:keydown.escape)': 'closed.emit()' },
})
export class SellDialog implements OnInit {
  private readonly store = inject(StocksStore);
  private readonly calendar = inject(CalendarApiService);

  readonly item = input.required<WatchItem>();
  readonly holding = input.required<Holding>();
  readonly closed = output<void>();

  protected readonly purchasedOn = signal('');
  protected readonly invested = signal<string | number | null>('');
  protected readonly soldOn = signal(todayIso());
  protected readonly proceeds = signal<string | number | null>('');
  /** Accounts the money can go into, and the one chosen (null = don't add it to an account). */
  protected readonly accounts = signal<Account[]>([]);
  protected readonly accountId = signal<number | null>(null);
  protected readonly saving = signal(false);
  protected readonly error = signal<string | null>(null);

  protected readonly usd = formatUsd;
  protected readonly today = todayIso();

  /** Shown as a hint for the amount: what the shares are worth at the latest close. */
  protected readonly worthNow = computed(() => this.holding().value);

  /** Sale amount minus cost, worked out as the boxes are filled in. */
  protected readonly profit = computed(() => {
    const cost = this.number(this.invested());
    const got = this.number(this.proceeds());
    if (cost === null || got === null) return null;
    const profit = Math.round((got - cost) * 100) / 100;
    return { profit, pct: cost > 0 ? (profit / cost) * 100 : null };
  });

  protected signedUsd = formatSignedUsd;
  protected signedPct = formatSignedPct;

  constructor() {
    // Defaults come from the purchase; every one can be changed here.
    queueMicrotask(() => {
      const h = this.holding();
      this.purchasedOn.set(h.bought_on);
      this.invested.set(h.invested === null ? '' : String(h.invested));
    });
  }

  ngOnInit(): void {
    this.calendar.getAccounts().subscribe({
      next: (accounts) => {
        this.accounts.set(accounts);
        // Suggest the investment account (or the only one); "Don't add" stays one click away.
        const pick = accounts.find((a) => a.kind === 'investment') ?? (accounts.length === 1 ? accounts[0] : null);
        this.accountId.set(pick?.id ?? null);
      },
      error: () => this.accounts.set([]), // selling still works without an account
    });
  }

  protected chooseAccount(value: string): void {
    this.accountId.set(value === '' ? null : Number(value));
  }

  protected trend(n: number): 'up' | 'down' | 'flat' {
    return n > 0.005 ? 'up' : n < -0.005 ? 'down' : 'flat';
  }

  protected submit(): void {
    const proceeds = this.number(this.proceeds());
    const invested = this.number(this.invested());
    if (!this.purchasedOn() || !this.soldOn()) return this.error.set('Choose both dates.');
    if (this.soldOn() < this.purchasedOn()) return this.error.set("The sell date can't be before the purchase date.");
    if (proceeds === null || proceeds < 0) return this.error.set('Enter the amount you sold it for (0 or more).');
    if (this.isFilled(this.invested()) && (invested === null || invested < 0)) {
      return this.error.set('Money put in must be 0 or more.');
    }
    if (this.accountId() !== null && proceeds === 0) {
      return this.error.set('There is no money to add to the account. Choose "Don\'t add" or enter the amount.');
    }
    this.error.set(null);
    this.saving.set(true);
    this.store
      .sellHolding(this.holding().id, {
        purchased_on: this.purchasedOn(),
        sold_on: this.soldOn(),
        invested: invested,
        proceeds,
        account_id: this.accountId(),
      })
      .subscribe({
        next: () => this.closed.emit(),
        error: (err) => {
          this.saving.set(false);
          this.error.set(errorDetail(err));
        },
      });
  }

  private isFilled(value: unknown): boolean {
    return value !== null && value !== undefined && String(value).trim() !== '';
  }

  /** A number box bound with ngModel gives a number (or null when empty), not text. */
  private number(value: unknown): number | null {
    if (value === null || value === undefined || String(value).trim() === '') return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }
}
