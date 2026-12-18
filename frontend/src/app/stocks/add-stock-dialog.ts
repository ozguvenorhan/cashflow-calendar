import { Component, inject, output, signal } from '@angular/core';
import { toObservable, toSignal } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { catchError, debounceTime, distinctUntilChanged, finalize, of, switchMap } from 'rxjs';

import { SearchHit } from '../core/stock-models';
import { StocksApiService } from '../core/stocks-api.service';
import { StocksStore } from '../core/stocks-store';
import { errorDetail } from '../core/calendar-store';

/** Pick a NASDAQ stock by name or symbol and say how many shares you own (0 if you just follow it). */
@Component({
  selector: 'app-add-stock-dialog',
  imports: [FormsModule],
  templateUrl: './add-stock-dialog.html',
  styleUrl: './add-stock-dialog.scss',
  host: { '(document:keydown.escape)': 'closed.emit()' },
})
export class AddStockDialog {
  private readonly api = inject(StocksApiService);
  private readonly store = inject(StocksStore);

  readonly closed = output<void>();

  protected readonly query = signal('');
  protected readonly shares = signal('0');
  protected readonly invested = signal('');
  protected readonly picked = signal<SearchHit | null>(null);
  protected readonly saving = signal(false);
  protected readonly searching = signal(false);
  protected readonly error = signal<string | null>(null);

  private readonly found = toSignal(
    toObservable(this.query).pipe(
      debounceTime(250),
      distinctUntilChanged(),
      switchMap((q) => {
        const text = q.trim();
        if (text.length < 2) {
          this.searching.set(false);
          return of<SearchHit[]>([]);
        }
        this.searching.set(true);
        return this.api.search(text).pipe(
          catchError(() => of<SearchHit[]>([])),
          finalize(() => this.searching.set(false)),
        );
      }),
    ),
    { initialValue: [] as SearchHit[] },
  );

  /** Suggestions, hidden once one has been chosen. */
  protected hits(): SearchHit[] {
    return this.picked() ? [] : this.found();
  }

  protected hasShares(): boolean {
    return Number(this.shares()) > 0;
  }

  /** True when a search finished and found nothing worth showing. */
  protected noMatch(): boolean {
    return !this.searching() && !this.picked() && this.query().trim().length >= 2 && this.found().length === 0;
  }

  protected onType(value: string): void {
    this.query.set(value);
    this.picked.set(null);
    this.error.set(null);
  }

  protected pick(hit: SearchHit): void {
    this.picked.set(hit);
    this.query.set(hit.symbol);
  }

  protected submit(): void {
    const symbol = (this.picked()?.symbol ?? this.query()).trim().toUpperCase();
    const shares = Number(this.shares() || 0);
    const invested = this.invested().trim() === '' ? null : Number(this.invested());
    if (!/^[A-Z0-9.\-]{1,10}$/.test(symbol)) {
      this.error.set('Type a company name or a NASDAQ symbol, like NVDA.');
      return;
    }
    if (!Number.isFinite(shares) || shares < 0) {
      this.error.set('Shares must be 0 or more.');
      return;
    }
    if (invested !== null && (!Number.isFinite(invested) || invested < 0)) {
      this.error.set('Money put in must be 0 or more.');
      return;
    }
    this.saving.set(true);
    this.error.set(null);
    this.store.followWith(symbol, shares > 0 ? { shares, invested } : null).subscribe({
      next: () => this.closed.emit(),
      error: (err) => {
        this.saving.set(false);
        this.error.set(errorDetail(err));
      },
    });
  }
}
