import {
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  output,
  signal,
} from '@angular/core';

import { CalendarStore, windowAround } from '../core/calendar-store';
import { addDays, addMonths, fromIso, monthWeeks, quarterIndex, todayIso, toIso } from '../core/date-utils';
import { DateRange } from '../core/models';
import { formatCompact } from '../core/money';

const MAX_DOTS = 3;
const MIN_MONTH_WIDTH = 150; // px; narrower months aren't readable
const GAP = 16; // px; matches the grid gap (1rem)
const CARD_ASPECT = 0.9; // preferred month height / width
const MIN_EXTEND_QUARTERS = 4; // grow a year at a time when nearing either edge
const MIN_MAX_QUARTERS = 16; // keep at least four years rendered (and loaded)
const MAX_QUARTERS_LIMIT = 24; // the cash-flow API serves at most six years at once
const MAX_VISIBLE_MONTHS = 20; // more than this on screen wouldn't leave room to scroll in the window
const BUFFER_QUARTERS = 2; // rows kept beyond a navigation target so the window won't change mid-scroll

interface MiniMonth {
  key: string; // first day, YYYY-MM-01
  month: number;
  year: number;
  first: Date;
  name: string;
  weeks: string[][];
  end: string;
}

interface DayInfo {
  dots: string[];
  tip: string;
}

/** Infinitely scrolling grid of months: a chosen number per row, as many rows as the height allows. */
@Component({
  selector: 'app-calendar-year',
  templateUrl: './calendar-year.html',
  styleUrl: './calendar-year.scss',
  host: { '(scroll)': 'onScroll()', '(scrollend)': 'onScrollEnd()' },
})
export class CalendarYear {
  protected readonly store = inject(CalendarStore);
  private readonly host: HTMLElement = inject(ElementRef).nativeElement;
  private readonly injector = inject(Injector);
  private readonly destroyRef = inject(DestroyRef);

  readonly createEvent = output<DateRange>();

  /** Size of the scroll area; columns and rows follow from it and the chosen months per row. */
  private readonly size = signal({ width: 1200, height: 800 });
  /** Months per row: the chosen number, fewer if they wouldn't fit side by side. */
  readonly columns = computed(() =>
    Math.max(1, Math.min(this.store.monthsPerRow(), Math.floor(this.size().width / MIN_MONTH_WIDTH))),
  );
  /** Rows that fit the height, keeping each month about as tall as it is wide. */
  readonly rows = computed(() => {
    const { width, height } = this.size();
    const cardWidth = (width - (this.columns() - 1) * GAP) / this.columns();
    const rows = Math.max(1, Math.round(height / (cardWidth * CARD_ASPECT + GAP)));
    return Math.min(rows, Math.max(1, Math.floor(MAX_VISIBLE_MONTHS / this.columns())));
  });
  readonly visibleCount = computed(() => this.columns() * this.rows());

  protected readonly weekdays = ['M', 'T', 'W', 'T', 'F', 'S', 'S'];
  protected readonly today = todayIso();
  protected readonly compact = formatCompact;

  /** Month key of an in-flight programmatic scroll; scroll tracking pauses until it arrives. */
  private target: string | null = null;
  private targetTimer = 0;
  private adjusting = false;
  /** Absolute index of today's month; rows are aligned so this month starts a row. */
  private readonly anchor = new Date().getFullYear() * 12 + new Date().getMonth();
  private frame = 0;

  /**
   * Window sizes follow what's on screen. Extending at half a screen from an edge must leave
   * the view away from the opposite edge too, or the window would flip back and forth
   * (the scrollbar jumping) when many months are visible at once.
   */
  private extendQuarters(): number {
    return Math.max(MIN_EXTEND_QUARTERS, Math.ceil(this.visibleCount() / 6));
  }

  private maxQuarters(): number {
    const needed = Math.ceil((this.visibleCount() * 2.5) / 3) + this.extendQuarters() + 1;
    return Math.min(MAX_QUARTERS_LIMIT, Math.max(MIN_MAX_QUARTERS, needed));
  }

  protected readonly months = computed<MiniMonth[]>(() => {
    const { first, last } = this.store.quarterWindow();
    const cols = this.columns();
    // The window is whole quarters; start at the first row boundary inside it so rows line up
    // with today's month whatever the number of columns.
    const windowStart = first * 3;
    const windowEnd = last * 3 + 2;
    const startIndex = windowStart + (((this.anchor - windowStart) % cols) + cols) % cols;
    const start = new Date(Math.floor(startIndex / 12), startIndex % 12, 1);
    return Array.from({ length: windowEnd - startIndex + 1 }, (_, i) => {
      const d = addMonths(start, i);
      return {
        key: toIso(d),
        month: d.getMonth(),
        year: d.getFullYear(),
        first: d,
        name: d.toLocaleDateString(undefined, { month: 'long' }),
        weeks: monthWeeks(d),
        end: toIso(new Date(d.getFullYear(), d.getMonth() + 1, 0)),
      };
    });
  });

  /** Number of plans touching each month, keyed by month key. */
  protected readonly planCounts = computed(() => {
    const events = this.store.events();
    const counts: Record<string, number> = {};
    for (const m of this.months()) {
      counts[m.key] = events.filter((e) => e.start_date <= m.end && e.end_date >= m.key).length;
    }
    return counts;
  });

  /** Per-day markers, precomputed so the template doesn't rebuild them for every cell. */
  protected readonly dayInfo = computed(() => {
    const byDay = this.store.eventsByDay();
    const markers = this.store.cashMarkersByDay();
    const info: Partial<Record<string, DayInfo>> = {};
    for (const iso of new Set([...Object.keys(byDay), ...Object.keys(markers)])) {
      const events = byDay[iso] ?? [];
      const lines = events.map((e) => `• ${e.title}`);
      info[iso] = {
        dots: [...events.map((e) => e.color), ...(markers[iso] ?? [])].slice(0, MAX_DOTS),
        tip: lines.join('\n'),
      };
    }
    return info;
  });

  constructor() {
    // Changing the layout moves rows around: keep the current month in view.
    let lastColumns = this.columns();
    effect(() => {
      const columns = this.columns();
      this.rows();
      if (columns === lastColumns) return;
      lastColumns = columns;
      afterNextRender(() => this.scrollToMonth(this.store.month(), 'instant'), { injector: this.injector });
    });

    afterNextRender(() => {
      const measure = () => {
        const { clientWidth: width, clientHeight: height } = this.host;
        const size = this.size();
        if (width && height && (width !== size.width || height !== size.height)) {
          this.size.set({ width, height });
        }
      };
      measure();
      const resize = new ResizeObserver(() => {
        const before = this.visibleCount();
        measure();
        if (this.visibleCount() !== before) {
          afterNextRender(() => this.scrollToMonth(this.store.month(), 'instant'), { injector: this.injector });
        }
      });
      resize.observe(this.host);
      this.destroyRef.onDestroy(() => {
        resize.disconnect();
        clearTimeout(this.targetTimer);
        cancelAnimationFrame(this.frame);
      });
      this.scrollToMonth(this.store.month(), 'instant');
    });
  }

  /** Scroll so the row containing `d` is at the top. */
  scrollToMonth(d: Date, behavior: ScrollBehavior = 'smooth'): void {
    const start = this.rowStart(d);
    const key = toIso(start);
    // Update the title right away; page steps build on this even before the scroll arrives.
    this.store.month.set(start);
    this.setTarget(key);

    const q = quarterIndex(start);
    const { first, last } = this.store.quarterWindow();
    // After a window change, only scroll if no newer navigation has replaced this one.
    const scrollLater = (b: ScrollBehavior) => () => {
      if (this.target === key) this.scrollToCard(key, b);
    };
    if (q < first || q > last) {
      // Far away: re-center the window and jump there.
      this.store.quarterWindow.set(windowAround(start));
      afterNextRender(scrollLater('instant'), { injector: this.injector });
    } else if (q - first < BUFFER_QUARTERS) {
      this.changeWindow('up', scrollLater(behavior));
    } else if (last - q < BUFFER_QUARTERS) {
      this.changeWindow('down', scrollLater(behavior));
    } else {
      this.scrollToCard(key, behavior);
    }
  }

  /** Scroll one screen (two rows) up or down. */
  scrollPage(direction: 1 | -1): void {
    this.scrollToMonth(addMonths(this.store.month(), direction * this.visibleCount()));
  }

  protected onScroll(): void {
    cancelAnimationFrame(this.frame);
    this.frame = requestAnimationFrame(() => {
      if (this.target) {
        if (this.atCard(this.target)) this.clearTarget();
        return;
      }
      this.trackTopMonth();
      this.extendNearEdges();
    });
  }

  protected onScrollEnd(): void {
    // A smooth scroll interrupted by a newer one also ends; keep the newer target then.
    if (this.target && this.atCard(this.target)) this.clearTarget();
  }

  private clearTarget(): void {
    this.target = null;
    clearTimeout(this.targetTimer);
  }

  private atCard(key: string): boolean {
    const card = this.card(key);
    return !card || Math.abs(card.offsetTop - this.host.scrollTop) < 2;
  }

  protected isSelected(iso: string): boolean {
    const { start, end } = this.store.selection();
    return iso >= start && iso <= end;
  }

  /**
   * True when a selected day begins (side -1) or ends (side 1) its band within a week row:
   * the neighbour on that side is outside the selection, outside the month, or off the row.
   */
  protected bandEdge(iso: string, column: number, month: number, side: -1 | 1): boolean {
    if (!this.isSelected(iso)) return false;
    if (column === (side === -1 ? 0 : 6)) return true;
    const neighbour = toIso(addDays(fromIso(iso), side));
    return !this.inMonth(neighbour, month) || !this.isSelected(neighbour);
  }

  protected inMonth(iso: string, month: number): boolean {
    return fromIso(iso).getMonth() === month;
  }

  protected dayNumber(iso: string): number {
    return fromIso(iso).getDate();
  }

  protected startDrag(iso: string, ev: MouseEvent): void {
    if (ev.button !== 0) return;
    // preventDefault stops text selection while dragging but also keeps focus where it was;
    // blur explicitly so e.g. the note textarea saves before the selection changes.
    (document.activeElement as HTMLElement | null)?.blur();
    ev.preventDefault();
    this.store.beginSelect(iso, ev.shiftKey);
  }

  private setTarget(key: string): void {
    this.target = key;
    clearTimeout(this.targetTimer);
    // Fallback for browsers without 'scrollend', or when the user interrupts the scroll.
    this.targetTimer = window.setTimeout(() => {
      this.clearTarget();
      this.trackTopMonth();
    }, 1500);
  }

  private scrollToCard(key: string, behavior: ScrollBehavior): void {
    const card = this.card(key);
    if (!card || this.atCard(key)) {
      this.clearTarget();
      return;
    }
    this.host.scrollTo({ top: card.offsetTop, behavior });
    if (behavior !== 'smooth') this.clearTarget();
  }

  /**
   * Grow the window by a year on one side (trimming the other side beyond MAX_QUARTERS) while
   * keeping the top visible month exactly where it is.
   */
  private changeWindow(direction: 'up' | 'down', then?: () => void): void {
    this.adjusting = true;
    const anchor = this.topCard();
    const anchorKey = anchor?.dataset['month'];
    const offset = anchor ? anchor.offsetTop - this.host.scrollTop : 0;
    // Scroll snapping would re-snap after the DOM change and fight the restore below.
    this.host.style.scrollSnapType = 'none';

    const extend = this.extendQuarters();
    const max = this.maxQuarters();
    this.store.quarterWindow.update(({ first, last }) =>
      direction === 'down'
        ? { first: Math.max(first, last + extend - max + 1), last: last + extend }
        : { first: first - extend, last: Math.min(last, first - extend + max - 1) },
    );

    afterNextRender(
      () => {
        const card = anchorKey ? this.card(anchorKey) : null;
        if (card) this.host.scrollTop = card.offsetTop - offset;
        requestAnimationFrame(() => (this.host.style.scrollSnapType = ''));
        this.adjusting = false;
        then?.();
      },
      { injector: this.injector },
    );
  }

  /** Keep store.month in sync with the first month visible at the top. */
  private trackTopMonth(): void {
    const key = this.topCard()?.dataset['month'];
    if (key && key !== toIso(this.store.month())) this.store.month.set(fromIso(key));
  }

  /** Grow the window when within half a screen of either end. */
  private extendNearEdges(): void {
    if (this.adjusting) return;
    const { scrollTop, scrollHeight, clientHeight } = this.host;
    const near = clientHeight / 2;
    if (scrollHeight - scrollTop - clientHeight < near) this.changeWindow('down');
    else if (scrollTop < near) this.changeWindow('up');
  }

  private topCard(): HTMLElement | undefined {
    const top = this.host.scrollTop;
    return Array.from(this.host.querySelectorAll<HTMLElement>('[data-month]')).find(
      (c) => c.offsetTop + c.offsetHeight / 2 > top,
    );
  }

  private card(key: string): HTMLElement | null {
    return this.host.querySelector<HTMLElement>(`[data-month="${key}"]`);
  }

  /** First month of the row containing d (rows are aligned so today's month starts one). */
  private rowStart(d: Date): Date {
    const index = d.getFullYear() * 12 + d.getMonth();
    const cols = this.columns();
    const start = index - ((((index - this.anchor) % cols) + cols) % cols);
    return new Date(Math.floor(start / 12), start % 12, 1);
  }
}
