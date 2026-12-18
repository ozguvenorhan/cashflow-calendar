import { Injectable, computed, effect, inject, signal, untracked } from '@angular/core';
import { HttpErrorResponse } from '@angular/common/http';
import { Observable, forkJoin, tap } from 'rxjs';

import { CalendarApiService } from './calendar-api.service';
import {
  addDays,
  addMonths,
  fromIso,
  monthWeeks,
  orderedRange,
  quarterIndex,
  quarterStart,
  startOfMonth,
  toIso,
  todayIso,
} from './date-utils';
import { dayDelta } from './money';
import {
  Account,
  AccountInput,
  BalanceAccount,
  CalendarEvent,
  CalendarEventInput,
  CashDay,
  CashFlow,
  CashFlowInput,
  DateRange,
  DayNote,
} from './models';

export type CalendarView = 'month' | 'year';

/** Range of absolute quarters (see quarterIndex) rendered by the scrolling year view. */
export interface QuarterWindow {
  first: number;
  last: number;
}

/** Initial year-view window: one year above the given month's quarter and two years below. */
export function windowAround(d: Date): QuarterWindow {
  const q = quarterIndex(d);
  return { first: q - 4, last: q + 7 };
}

/** Signal-based state for the calendar: view, visible month, selection, events and notes. */
@Injectable({ providedIn: 'root' })
export class CalendarStore {
  private readonly api = inject(CalendarApiService);

  readonly view = signal<CalendarView>(initialView());
  /** Month view: the shown month. Year view: the top-left month currently scrolled into view. */
  readonly month = signal(startOfMonth(new Date()));
  readonly weeks = computed(() => monthWeeks(this.month()));
  readonly quarterWindow = signal<QuarterWindow>(windowAround(this.month()));
  readonly visibleRange = computed<DateRange>(
    () => {
      if (this.view() === 'year') {
        const { first, last } = this.quarterWindow();
        return {
          start: toIso(quarterStart(first)),
          // +2 months: the year grid is shifted so it may end up to two months past the last quarter.
          end: toIso(addDays(addMonths(quarterStart(last + 1), 2), -1)),
        };
      }
      const weeks = this.weeks();
      return { start: weeks[0][0], end: weeks[weeks.length - 1][6] };
    },
    // Only reload when the range really changes (e.g. not while scrolling inside year view).
    { equal: sameRange },
  );

  readonly selection = signal<DateRange>({ start: todayIso(), end: todayIso() });
  readonly events = signal<CalendarEvent[]>([]);
  readonly notes = signal<Record<string, string>>({});
  readonly error = signal<string | null>(null);

  // Money: accounts, cash-flow rules, and computed day balances for the loaded range.
  readonly accounts = signal<Account[]>([]);
  readonly flows = signal<CashFlow[]>([]);
  readonly cashDays = signal<Record<string, CashDay>>({});
  // On by default; an explicit choice (saved as '0' or '1') wins.
  readonly showBalances = signal(readPref('showBalances') !== '0');
  private readonly balanceChoice = signal<BalanceAccount | null>(
    parseBalanceAccount(readPref('balanceAccount')),
  );

  /** The account whose balance the calendar shows (falls back if the saved one is gone). */
  readonly balanceAccount = computed<BalanceAccount>(() => {
    const choice = this.balanceChoice();
    const accounts = this.accounts();
    if (choice === 'all' || (choice !== null && accounts.some((a) => a.id === choice))) {
      return choice;
    }
    // Nothing saved: the common budget account, else any budget account, else the first.
    const budget = accounts.find((a) => a.kind === 'budget' && a.shared) ?? accounts.find((a) => a.kind === 'budget');
    return (budget ?? accounts[0])?.id ?? 'all';
  });

  /** End-of-day balance and that day's net change for the chosen account, per loaded day. */
  readonly dayBalances = computed(() => {
    const account = this.balanceAccount();
    const out: Record<string, { balance: number; net: number } | undefined> = {};
    for (const day of Object.values(this.cashDays())) {
      const balance = balanceOf(day, account);
      if (balance === null) continue;
      out[day.date] = { balance, net: dayDelta(day, account) };
    }
    return out;
  });

  /** Range that `events`/`notes` actually hold (set when a load completes). */
  private readonly loadedRange = signal<DateRange | null>(null);
  /** Data for the selection when it lies outside the visible range (e.g. after navigating away). */
  private readonly selectionData = signal<SelectionData | null>(null);

  /** Events per visible day, used by the year view for its per-day markers. */
  readonly eventsByDay = computed(() => {
    const { start, end } = this.visibleRange();
    const byDay: Record<string, CalendarEvent[]> = {};
    for (const e of this.events()) {
      const last = e.end_date < end ? e.end_date : end;
      let d = fromIso(e.start_date > start ? e.start_date : start);
      for (let iso = toIso(d); iso <= last; d = addDays(d, 1), iso = toIso(d)) {
        (byDay[iso] ??= []).push(e);
      }
    }
    return byDay;
  });

  private dragAnchor: string | null = null;
  private monthBeforeYear: Date | null = null;
  private loadSeq = 0;
  private selectionSeq = 0;

  private readonly selectionInLoaded = computed(() => contains(this.loadedRange(), this.selection()));

  /**
   * True once the panel's data for the selection has arrived. Until then the panel must not
   * offer to save a note: an empty-looking note would overwrite the real one.
   */
  readonly selectionReady = computed(() => {
    const data = this.selectionData();
    return this.selectionInLoaded() || (!!data && sameRange(data.range, this.selection()));
  });

  readonly selectedEvents = computed(() => {
    const { start, end } = this.selection();
    const source = this.selectionInLoaded() ? this.events() : (this.selectionData()?.events ?? []);
    return source.filter((e) => e.start_date <= end && e.end_date >= start);
  });

  /** Cash days of the selection, in date order, wherever it is. */
  readonly selectionCash = computed<CashDay[]>(() => {
    const source = this.selectionInLoaded() ? this.cashDays() : (this.selectionData()?.cash ?? {});
    const { start, end } = this.selection();
    return Object.values(source)
      .filter((d) => d.date >= start && d.date <= end)
      .sort((a, b) => a.date.localeCompare(b.date));
  });

  /** Notes by day for the selection, wherever it is. */
  readonly selectionNotes = computed(() =>
    this.selectionInLoaded() ? this.notes() : (this.selectionData()?.notes ?? {}),
  );

  constructor() {
    effect(() => this.load(this.visibleRange()));
    // Selections are normally made on visible days; after navigating away they may not be.
    effect(() => {
      const selection = this.selection();
      if (!contains(this.visibleRange(), selection)) untracked(() => this.loadSelection(selection));
    });
  }

  load(range: DateRange = this.visibleRange()): void {
    // Ranges change quickly while scrolling; only the latest response may win.
    const seq = ++this.loadSeq;
    forkJoin({
      events: this.api.getEvents(range.start, range.end),
      notes: this.api.getNotes(range.start, range.end),
      cash: this.api.getCashDays(range.start, range.end),
      // Small lists, refreshed with every load so balances and rules never disagree.
      accounts: this.api.getAccounts(),
      flows: this.api.getFlows(),
    }).subscribe({
      next: ({ events, notes, cash, accounts, flows }) => {
        if (seq !== this.loadSeq) return;
        this.events.set(events);
        this.notes.set(toNoteMap(notes));
        this.cashDays.set(toCashMap(cash));
        this.accounts.set(accounts);
        this.flows.set(flows);
        this.loadedRange.set(range);
      },
      error: (err) => this.fail('Could not load calendar data', err),
    });
  }

  private loadSelection(range: DateRange): void {
    const seq = ++this.selectionSeq;
    forkJoin({
      events: this.api.getEvents(range.start, range.end),
      notes: this.api.getNotes(range.start, range.end),
      cash: this.api.getCashDays(range.start, range.end),
    }).subscribe({
      next: ({ events, notes, cash }) => {
        if (seq !== this.selectionSeq) return;
        this.selectionData.set({ range, events, notes: toNoteMap(notes), cash: toCashMap(cash) });
      },
      error: (err) => this.fail('Could not load the selected days', err),
    });
  }

  /** Reload everything the UI shows (after a change, or to pick up changes made elsewhere). */
  reload(): void {
    this.load();
    const selection = this.selection();
    if (!contains(this.visibleRange(), selection)) this.loadSelection(selection);
  }

  /** After a money change: refresh the rules and every balance on screen. */
  private reloadMoney(): void {
    this.reload();
  }

  /** Months per row in the year view (the screen may fit fewer). */
  readonly monthsPerRow = signal(clampMonthsPerRow(Number(readPref('monthsPerRow')) || 3));

  setMonthsPerRow(n: number): void {
    const value = clampMonthsPerRow(n);
    this.monthsPerRow.set(value);
    writePref('monthsPerRow', String(value));
  }

  setShowBalances(show: boolean): void {
    this.showBalances.set(show);
    writePref('showBalances', show ? '1' : '0');
  }

  setBalanceAccount(account: BalanceAccount): void {
    this.balanceChoice.set(account);
    writePref('balanceAccount', String(account));
  }

  // Money changes return the request so the dialog can stay open (and show why) on failure.

  saveFlow(input: CashFlowInput, id?: number): Observable<unknown> {
    const req = id ? this.api.updateFlow(id, input) : this.api.createFlow(input);
    return req.pipe(tap(() => this.reloadMoney()));
  }

  deleteFlow(id: number): Observable<unknown> {
    return this.api.deleteFlow(id).pipe(tap(() => this.reloadMoney()));
  }

  saveAccount(input: AccountInput, id?: number): Observable<unknown> {
    const req = id ? this.api.updateAccount(id, input) : this.api.createAccount(input);
    return req.pipe(tap(() => this.reloadMoney()));
  }

  deleteAccount(id: number): Observable<unknown> {
    return this.api.deleteAccount(id).pipe(tap(() => this.reloadMoney()));
  }

  /** Move one month back/forward in month view. */
  step(direction: 1 | -1): void {
    this.month.update((m) => addMonths(m, direction));
  }

  setView(view: CalendarView): void {
    if (view === this.view()) return;
    if (view === 'year') {
      this.monthBeforeYear = this.month();
      this.quarterWindow.set(windowAround(this.month()));
    } else if (
      this.monthBeforeYear &&
      quarterIndex(this.monthBeforeYear) === quarterIndex(this.month())
    ) {
      // The year view aligns to the quarter's first month; if the user didn't scroll away,
      // return to the month they came from.
      this.month.set(this.monthBeforeYear);
    } else {
      // Otherwise open the selected day's month if it's on screen (the top-left month of the
      // year view is often just the start of its quarter, not the month being worked on).
      const selected = startOfMonth(fromIso(this.selection().start));
      const top = this.month();
      if (selected >= top && selected < addMonths(top, 6)) this.month.set(selected);
    }
    this.view.set(view);
    const url = new URL(location.href);
    url.searchParams.set('view', view);
    history.replaceState(history.state, '', url);
  }

  openMonth(month: Date): void {
    this.monthBeforeYear = null;
    this.month.set(startOfMonth(month));
    this.setView('month');
  }

  goToday(): void {
    this.month.set(startOfMonth(new Date()));
    this.select(todayIso(), todayIso());
  }

  select(a: string, b: string): void {
    this.selection.set(orderedRange(a, b));
  }

  /** Start a mouse selection; with `extend` (shift-click) grow the current selection instead. */
  beginSelect(iso: string, extend: boolean): void {
    if (extend) {
      this.select(this.selection().start, iso);
      return;
    }
    this.dragAnchor = iso;
    this.select(iso, iso);
  }

  extendSelect(iso: string): void {
    if (this.dragAnchor) this.select(this.dragAnchor, iso);
  }

  endSelect(): void {
    this.dragAnchor = null;
  }

  saveEvent(input: CalendarEventInput, id?: number): void {
    const req = id ? this.api.updateEvent(id, input) : this.api.createEvent(input);
    req.subscribe({
      next: () => this.reload(),
      error: (err) => this.fail('Could not save event', err),
    });
  }

  toggleCompleted(event: CalendarEvent): void {
    const { id, ...input } = event;
    this.saveEvent({ ...input, completed: !event.completed }, id);
  }

  deleteEvent(id: number): void {
    this.api.deleteEvent(id).subscribe({
      next: () => this.reload(),
      error: (err) => this.fail('Could not delete event', err),
    });
  }

  saveNote(date: string, content: string): void {
    this.api.saveNote(date, content).subscribe({
      next: (note: DayNote | null) => {
        const apply = (notes: Record<string, string>) => {
          const next = { ...notes };
          if (note) next[date] = note.content;
          else delete next[date];
          return next;
        };
        this.notes.update(apply);
        this.selectionData.update((data) => data && { ...data, notes: apply(data.notes) });
      },
      error: (err) => this.fail('Could not save note', err),
    });
  }

  private fail(message: string, err: unknown): void {
    console.error(message, err);
    this.error.set(`${message}: ${errorDetail(err)}`);
  }
}

interface SelectionData {
  range: DateRange;
  events: CalendarEvent[];
  notes: Record<string, string>;
  cash: Record<string, CashDay>;
}

function toCashMap(days: CashDay[]): Record<string, CashDay> {
  return Object.fromEntries(days.map((d) => [d.date, d]));
}

/** Balance of one account, or the sum over opened accounts; null if none is open yet. */
export function balanceOf(day: CashDay, account: BalanceAccount): number | null {
  if (account !== 'all') return day.balances[account] ?? null;
  const open = Object.values(day.balances).filter((b): b is number => b !== null);
  return open.length ? open.reduce((a, b) => a + b, 0) : null;
}

export function errorDetail(err: unknown): string {
  if (err instanceof HttpErrorResponse) {
    const detail = err.error?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg);
    if (err.status === 401) return 'your session has expired. Sign out and sign in again.';
    if (err.status === 403) return 'you are not allowed to do that.';
    if ([0, 502, 503, 504].includes(err.status)) return 'is the backend running on port 8000?';
    return err.message;
  }
  return String(err);
}

// Display preferences are per-browser conveniences; storage may be unavailable.
function readPref(key: string): string | null {
  try {
    return localStorage.getItem(`calendar.${key}`);
  } catch {
    return null;
  }
}

export const MIN_MONTHS_PER_ROW = 1;
export const MAX_MONTHS_PER_ROW = 8;

function clampMonthsPerRow(n: number): number {
  return Math.min(MAX_MONTHS_PER_ROW, Math.max(MIN_MONTHS_PER_ROW, Math.round(n) || 3));
}

function writePref(key: string, value: string): void {
  try {
    localStorage.setItem(`calendar.${key}`, value);
  } catch {
    // ignore
  }
}

function parseBalanceAccount(value: string | null): BalanceAccount | null {
  if (value === 'all') return value;
  const id = Number(value);
  return value && Number.isInteger(id) ? id : null;
}

function contains(outer: DateRange | null, inner: DateRange): boolean {
  return !!outer && inner.start >= outer.start && inner.end <= outer.end;
}

function sameRange(a: DateRange, b: DateRange): boolean {
  return a.start === b.start && a.end === b.end;
}

function toNoteMap(notes: DayNote[]): Record<string, string> {
  return Object.fromEntries(notes.map((n) => [n.note_date, n.content]));
}

function initialView(): CalendarView {
  return new URLSearchParams(location.search).get('view') === 'month' ? 'month' : 'year';
}
