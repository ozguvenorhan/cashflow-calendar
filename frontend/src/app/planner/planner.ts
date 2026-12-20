import { ThemeSwitch } from '../theme-switch/theme-switch';
import { Component, computed, inject, signal, viewChild } from '@angular/core';

import { CalendarMonth } from '../calendar-month/calendar-month';
import { CashflowDialog } from '../cashflow-dialog/cashflow-dialog';
import { CalendarYear } from '../calendar-year/calendar-year';
import { CalendarStore, MAX_MONTHS_PER_ROW, MIN_MONTHS_PER_ROW } from '../core/calendar-store';
import { BalanceAccount, CalendarEvent, CashDialogStart, DateRange } from '../core/models';
import { DayPanel } from '../day-panel/day-panel';

@Component({
  selector: 'app-planner',
  imports: [CalendarMonth, CalendarYear, CashflowDialog, DayPanel, ThemeSwitch],
  templateUrl: './planner.html',
  styleUrl: './planner.scss',
  host: { '(window:mouseup)': 'store.endSelect()' },
})
export class Planner {
  protected readonly store = inject(CalendarStore);
  protected readonly cashDialog = signal<CashDialogStart | null>(null);

  protected readonly min = MIN_MONTHS_PER_ROW;
  protected readonly max = MAX_MONTHS_PER_ROW;

  private readonly yearView = viewChild(CalendarYear);

  /** Month view only; the year view shows no date range. */
  protected readonly title = computed(() =>
    this.store.view() === 'month'
      ? this.store.month().toLocaleDateString(undefined, { month: 'long', year: 'numeric' })
      : '',
  );
  private readonly visibleMonths = computed(() => this.yearView()?.visibleCount() ?? 6);
  protected readonly stepLabel = computed(() =>
    this.store.view() === 'year' ? `${this.visibleMonths()} months` : 'month',
  );

  protected onBalanceAccount(value: string): void {
    const account: BalanceAccount = value === 'all' ? 'all' : Number(value);
    this.store.setBalanceAccount(account);
  }

  protected step(direction: 1 | -1): void {
    const yearView = this.yearView();
    if (yearView) yearView.scrollPage(direction);
    else this.store.step(direction);
  }

  protected goToday(): void {
    this.store.goToday();
    this.yearView()?.scrollToMonth(new Date());
  }

  /** Double-clicking a day selects it; the panel's form then plans for it. */
  protected openCreate(range: DateRange): void {
    this.store.select(range.start, range.end);
  }

  /** Loads the plan into the panel's form. */
  protected openEdit(event: CalendarEvent): void {
    this.store.select(event.start_date, event.start_date);
    this.store.editingEvent.set(event);
  }
}
