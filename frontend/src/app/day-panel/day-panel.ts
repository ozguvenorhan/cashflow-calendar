import { Component, computed, inject, linkedSignal, output } from '@angular/core';

import { CalendarStore } from '../core/calendar-store';
import { daysBetweenInclusive, formatLong, formatShort } from '../core/date-utils';
import { CalendarEvent, CashDialogStart, CashItem, FlowKind } from '../core/models';
import { dayDelta, formatMoney, formatSigned, roundCents } from '../core/money';

interface AccountRow {
  id: number;
  name: string;
  start: number | null; // balance before the selection (range only)
  end: number | null; // end-of-day balance of the last selected day
  net: number;
}

interface ItemRow {
  flowId: number;
  name: string;
  kind: FlowKind;
  color: string;
  count: number;
  amount: number; // signed: + income, − expense; transfers positive
  accounts: string;
}

@Component({
  selector: 'app-day-panel',
  templateUrl: './day-panel.html',
  styleUrl: './day-panel.scss',
})
export class DayPanel {
  protected readonly store = inject(CalendarStore);

  readonly editEvent = output<CalendarEvent>();
  readonly openCash = output<CashDialogStart>();

  protected readonly formatMoney = formatMoney;
  protected readonly formatSigned = formatSigned;

  protected readonly selection = this.store.selection;
  protected readonly isSingleDay = computed(() => this.selection().start === this.selection().end);
  protected readonly dayCount = computed(() =>
    daysBetweenInclusive(this.selection().start, this.selection().end),
  );

  protected readonly title = computed(() => {
    const { start, end } = this.selection();
    return start === end ? formatLong(start) : `${formatShort(start)} – ${formatShort(end)}`;
  });

  private readonly savedNote = computed(
    () => this.store.selectionNotes()[this.selection().start] ?? '',
  );
  // Draft resets whenever the selected day (or its saved note) changes.
  protected readonly draft = linkedSignal(() => this.savedNote());
  protected readonly dirty = computed(() => this.draft() !== this.savedNote());

  /** True when the selected day has a saved note that can be deleted. */
  protected readonly hasSavedNote = computed(() => this.savedNote().trim() !== '');

  protected deleteNote(): void {
    if (!this.store.selectionReady() || !this.confirmDeleteNote()) return;
    // An empty note is deleted by the backend.
    this.draft.set('');
    this.store.saveNote(this.selection().start, '');
  }

  protected saveNote(): void {
    if (!this.dirty() || !this.store.selectionReady()) return;
    // Emptying a saved note deletes it, so ask first and keep the note if declined.
    if (this.draft().trim() === '' && this.hasSavedNote() && !this.confirmDeleteNote()) {
      this.draft.set(this.savedNote());
      return;
    }
    this.store.saveNote(this.selection().start, this.draft());
  }

  private confirmDeleteNote(): boolean {
    return confirm(`Delete the note for ${formatLong(this.selection().start)}?`);
  }

  /** Balances per account for the selection: end of the last day, and before the first. */
  protected readonly accountRows = computed<AccountRow[]>(() => {
    const days = this.store.selectionCash();
    if (!days.length) return [];
    const first = days[0];
    const last = days[days.length - 1];
    return this.store.accounts().map((a) => {
      // Deltas only include changes the backend applied, so net always equals end − start.
      const net = roundCents(days.reduce((sum, d) => sum + dayDelta(d, a.id), 0));
      const firstBalance = first.balances[a.id] ?? null;
      return {
        id: a.id,
        name: a.name,
        start: firstBalance === null ? null : roundCents(firstBalance - dayDelta(first, a.id)),
        end: last.balances[a.id] ?? null,
        net,
      };
    });
  });

  protected readonly totalRow = computed(() => {
    const rows = this.accountRows().filter((r) => r.end !== null);
    if (rows.length < 2) return null;
    return {
      start: rows.every((r) => r.start !== null)
        ? roundCents(rows.reduce((s, r) => s + r.start!, 0))
        : null,
      end: roundCents(rows.reduce((s, r) => s + r.end!, 0)),
      net: roundCents(rows.reduce((s, r) => s + r.net, 0)),
    };
  });

  /** The selection's money items, grouped per rule (so a daily item shows once with a count). */
  protected readonly itemRows = computed<ItemRow[]>(() => {
    const rows = new Map<number, ItemRow>();
    for (const day of this.store.selectionCash()) {
      for (const item of day.items) {
        const row = rows.get(item.flow_id) ?? {
          flowId: item.flow_id,
          name: item.name,
          kind: item.kind,
          color: item.color,
          count: 0,
          amount: 0,
          accounts: this.itemAccounts(item),
        };
        row.count++;
        row.amount += item.kind === 'expense' ? -item.amount : item.amount;
        rows.set(item.flow_id, row);
      }
    }
    const order: Record<FlowKind, number> = { income: 0, expense: 1, transfer: 2 };
    return [...rows.values()].sort((a, b) => order[a.kind] - order[b.kind]);
  });

  protected readonly moneyTotals = computed(() => {
    const totals = { income: 0, expense: 0, transfer: 0 };
    for (const row of this.itemRows()) totals[row.kind] += Math.abs(row.amount);
    return totals;
  });

  protected addMoney(kind: FlowKind): void {
    this.openCash.emit({
      tab: 'flows',
      preset: {
        kind,
        start_date: this.selection().start,
        recurrence: kind === 'income' ? 'monthly' : 'once',
      },
    });
  }

  protected editMoney(flowId: number): void {
    this.openCash.emit({ tab: 'flows', flowId });
  }

  private itemAccounts(item: CashItem): string {
    const name = (id: number | null) => this.store.accounts().find((a) => a.id === id)?.name ?? '?';
    return item.kind === 'transfer'
      ? `${name(item.account_id)} → ${name(item.to_account_id)}`
      : name(item.account_id);
  }

  protected timeLabel(e: CalendarEvent): string {
    const range =
      e.start_date === e.end_date ? '' : `${formatShort(e.start_date)} – ${formatShort(e.end_date)}`;
    const time = e.all_day ? 'All day' : [e.start_time, e.end_time].filter(Boolean).join('–');
    return [range, time].filter(Boolean).join(' · ');
  }
}
