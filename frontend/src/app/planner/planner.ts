import { Component, computed, inject, signal, viewChild } from '@angular/core';

import { CalendarMonth } from '../calendar-month/calendar-month';
import { CashflowDialog } from '../cashflow-dialog/cashflow-dialog';
import { CalendarYear } from '../calendar-year/calendar-year';
import { CalendarStore, MAX_MONTHS_PER_ROW, MIN_MONTHS_PER_ROW } from '../core/calendar-store';
import { addMonths } from '../core/date-utils';
import { BalanceAccount, CalendarEvent, CashDialogStart, DateRange } from '../core/models';
import { DayPanel } from '../day-panel/day-panel';
import { EventDialog, EventSave } from '../event-dialog/event-dialog';

interface DialogState {
  event: CalendarEvent | null;
  range: DateRange | null;
}

@Component({
  selector: 'app-planner',
  imports: [CalendarMonth, CalendarYear, CashflowDialog, DayPanel, EventDialog],
  templateUrl: './planner.html',
  styleUrl: './planner.scss',
  host: { '(window:mouseup)': 'store.endSelect()' },
})
export class Planner {
  protected readonly store = inject(CalendarStore);
  protected readonly dialog = signal<DialogState | null>(null);
  protected readonly cashDialog = signal<CashDialogStart | null>(null);

  protected readonly min = MIN_MONTHS_PER_ROW;
  protected readonly max = MAX_MONTHS_PER_ROW;

  private readonly yearView = viewChild(CalendarYear);

  protected readonly title = computed(() => {
    const month = this.store.month();
    if (this.store.view() === 'month') {
      return month.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
    }
    // Year view: the months on screen, starting at the top-left visible one.
    const fmt = (d: Date) => d.toLocaleDateString(undefined, { month: 'short', year: 'numeric' });
    return `${fmt(month)} – ${fmt(addMonths(month, this.visibleMonths() - 1))}`;
  });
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

  protected openCreate(range: DateRange): void {
    this.store.select(range.start, range.end);
    this.dialog.set({ event: null, range });
  }

  protected openEdit(event: CalendarEvent): void {
    this.dialog.set({ event, range: null });
  }

  protected onSave({ id, input }: EventSave): void {
    this.store.saveEvent(input, id);
    this.dialog.set(null);
  }

  protected onDelete(id: number): void {
    this.store.deleteEvent(id);
    this.dialog.set(null);
  }
}
