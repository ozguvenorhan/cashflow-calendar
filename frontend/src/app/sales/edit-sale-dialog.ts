import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { CalendarApiService } from '../core/calendar-api.service';
import { errorDetail } from '../core/calendar-store';
import { todayIso } from '../core/date-utils';
import { Account } from '../core/models';
import { formatSignedPct, formatSignedUsd } from '../core/stock-format';
import { Sale } from '../core/stock-models';
import { StocksApiService } from '../core/stocks-api.service';

/** Correct a recorded sale: shares, both dates, what was paid and received, and the account it went into. */
@Component({
  selector: 'app-edit-sale-dialog',
  imports: [FormsModule],
  templateUrl: './edit-sale-dialog.html',
  styleUrl: '../stocks/sell-dialog.scss',
  host: { '(document:keydown.escape)': 'closed.emit()' },
})
export class EditSaleDialog implements OnInit {
  private readonly api = inject(StocksApiService);
  private readonly calendar = inject(CalendarApiService);

  readonly sale = input.required<Sale>();
  readonly closed = output<void>();
  /** The sale was saved. */
  readonly saved = output<void>();

  protected readonly shares = signal<string | number | null>('');
  protected readonly purchasedOn = signal('');
  protected readonly invested = signal<string | number | null>('');
  protected readonly soldOn = signal('');
  protected readonly proceeds = signal<string | number | null>('');
  protected readonly accounts = signal<Account[]>([]);
  protected readonly accountId = signal<number | null>(null);
  protected readonly saving = signal(false);
  protected readonly error = signal<string | null>(null);
  protected readonly today = todayIso();

  protected readonly profit = computed(() => {
    const cost = this.number(this.invested());
    const got = this.number(this.proceeds());
    if (cost === null || got === null) return null;
    const profit = Math.round((got - cost) * 100) / 100;
    return { profit, pct: cost > 0 ? (profit / cost) * 100 : null };
  });

  protected signedUsd = formatSignedUsd;
  protected signedPct = formatSignedPct;

  ngOnInit(): void {
    const s = this.sale();
    this.shares.set(s.shares);
    this.purchasedOn.set(s.purchased_on);
    this.invested.set(s.invested ?? '');
    this.soldOn.set(s.sold_on);
    this.proceeds.set(s.proceeds);
    this.accountId.set(s.account_id);
    this.calendar.getAccounts().subscribe({
      next: (accounts) => this.accounts.set(accounts),
      error: () => this.accounts.set([]),
    });
  }

  protected chooseAccount(value: string): void {
    this.accountId.set(value === '' ? null : Number(value));
  }

  protected trend(n: number): 'up' | 'down' | 'flat' {
    return n > 0.005 ? 'up' : n < -0.005 ? 'down' : 'flat';
  }

  protected submit(): void {
    const shares = this.number(this.shares());
    const proceeds = this.number(this.proceeds());
    const invested = this.number(this.invested());
    if (shares === null || shares <= 0) return this.error.set('Enter how many shares (more than 0).');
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
    this.api
      .updateSale(this.sale().id, {
        shares,
        purchased_on: this.purchasedOn(),
        sold_on: this.soldOn(),
        invested,
        proceeds,
        account_id: this.accountId(),
      })
      .subscribe({
        next: () => this.saved.emit(),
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
    if (!this.isFilled(value)) return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }
}
