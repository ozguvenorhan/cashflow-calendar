import { Component, computed, inject, output } from '@angular/core';

import { CalendarStore } from '../core/calendar-store';
import { daysBetweenInclusive, fromIso, todayIso } from '../core/date-utils';
import { CalendarEvent, DateRange } from '../core/models';
import { formatCellAmount, formatCompact, formatMoney, formatSigned } from '../core/money';

const MAX_LANES = 3;

interface Segment {
  event: CalendarEvent;
  col: number; // 1-based grid column
  span: number;
  lane: number;
  continuesBefore: boolean;
  continuesAfter: boolean;
}

interface WeekLayout {
  days: string[];
  segments: Segment[];
  hidden: number[]; // hidden event count per day column
}

@Component({
  selector: 'app-calendar-month',
  templateUrl: './calendar-month.html',
  styleUrl: './calendar-month.scss',
})
export class CalendarMonth {
  protected readonly store = inject(CalendarStore);

  readonly createEvent = output<DateRange>();
  readonly editEvent = output<CalendarEvent>();

  protected readonly weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  protected readonly maxLanes = MAX_LANES;
  protected readonly today = todayIso();
  protected readonly currentMonth = computed(() => this.store.month().getMonth());

  protected readonly layout = computed<WeekLayout[]>(() =>
    this.store.weeks().map((days) => layoutWeek(days, this.store.events())),
  );

  protected dayNumber(iso: string): number {
    return fromIso(iso).getDate();
  }

  protected inMonth(iso: string): boolean {
    return fromIso(iso).getMonth() === this.currentMonth();
  }

  protected isSelected(iso: string): boolean {
    const { start, end } = this.store.selection();
    return iso >= start && iso <= end;
  }

  protected startDrag(iso: string, ev: MouseEvent): void {
    if (ev.button !== 0) return;
    // preventDefault stops text selection while dragging but also keeps focus where it was;
    // blur explicitly so e.g. the note textarea saves before the selection changes.
    (document.activeElement as HTMLElement | null)?.blur();
    ev.preventDefault();
    this.store.beginSelect(iso, ev.shiftKey);
  }

  protected onBarClick(event: CalendarEvent, ev: MouseEvent): void {
    ev.stopPropagation();
    this.editEvent.emit(event);
  }

  protected readonly cellAmount = formatCellAmount;
  protected readonly compactAmount = formatCompact;

  protected balanceTitle(b: { balance: number; net: number }): string {
    const change = b.net ? ` (${formatSigned(b.net)} today)` : '';
    return `Balance at end of day: ${formatMoney(b.balance)}${change}`;
  }

  protected barLabel(event: CalendarEvent): string {
    return event.all_day || !event.start_time ? event.title : `${event.start_time} ${event.title}`;
  }
}

function layoutWeek(days: string[], events: CalendarEvent[]): WeekLayout {
  const weekStart = days[0];
  const weekEnd = days[6];
  const visible = events
    .filter((e) => e.start_date <= weekEnd && e.end_date >= weekStart)
    .sort(
      (a, b) =>
        a.start_date.localeCompare(b.start_date) ||
        b.end_date.localeCompare(a.end_date) ||
        (a.start_time ?? '').localeCompare(b.start_time ?? ''),
    );

  const lanes: number[][] = []; // occupied columns per lane
  const segments: Segment[] = [];
  const hidden = new Array(7).fill(0);

  for (const event of visible) {
    const segStart = event.start_date < weekStart ? weekStart : event.start_date;
    const segEnd = event.end_date > weekEnd ? weekEnd : event.end_date;
    const col = daysBetweenInclusive(weekStart, segStart);
    const span = daysBetweenInclusive(segStart, segEnd);
    const cols = Array.from({ length: span }, (_, i) => col + i);

    let lane = lanes.findIndex((used) => cols.every((c) => !used.includes(c)));
    if (lane === -1) {
      lane = lanes.length;
      lanes.push([]);
    }
    lanes[lane].push(...cols);

    if (lane < MAX_LANES) {
      segments.push({
        event,
        col,
        span,
        lane,
        continuesBefore: event.start_date < weekStart,
        continuesAfter: event.end_date > weekEnd,
      });
    } else {
      cols.forEach((c) => hidden[c - 1]++);
    }
  }

  return { days, segments, hidden };
}
