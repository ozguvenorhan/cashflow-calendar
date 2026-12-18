import { fromIso } from './date-utils';
import { BalanceAccount, CashDay, CashFlowInput, CashItem, FlowKind } from './models';

const amountFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const wholeFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const compactFormat = new Intl.NumberFormat(undefined, {
  notation: 'compact',
  maximumFractionDigits: 1,
});

export function formatMoney(n: number): string {
  return amountFormat.format(n);
}

/** Round to cents, so float leftovers like -3.5e-15 don't show as "−0". */
export function roundCents(n: number): number {
  return Math.round(n * 100) / 100 || 0;
}

export function formatSigned(n: number): string {
  const r = roundCents(n);
  const sign = r > 0 ? '+' : r < 0 ? '−' : '';
  return sign + amountFormat.format(Math.abs(r));
}

/** Change of one account (or the total of all accounts) on a day, as applied by the backend. */
export function dayDelta(day: CashDay, account: BalanceAccount): number {
  if (account !== 'all') return day.deltas[account] ?? 0;
  return roundCents(Object.values(day.deltas).reduce((a, b) => a + b, 0));
}

/** Short balance for a month-view day cell. */
export function formatCellAmount(n: number): string {
  return Math.abs(n) >= 100_000 ? compactFormat.format(n) : wholeFormat.format(n);
}

const compactWholeFormat = new Intl.NumberFormat(undefined, {
  notation: 'compact',
  maximumFractionDigits: 0,
});

/** Very short balance for a year-view day cell: 950, 4.5k, 44k, 102k, 1.2M. */
export function formatCompact(n: number): string {
  const abs = Math.abs(n);
  if (abs < 1000) return wholeFormat.format(n);
  if (abs < 10_000 || abs >= 1_000_000) return compactFormat.format(n);
  return compactWholeFormat.format(n);
}

export const FLOW_KIND_LABELS: Record<FlowKind, string> = {
  income: 'Income',
  expense: 'Expense',
  transfer: 'Transfer',
};

/** Effect of a cash item on the given account (or on the total of all accounts). */
export function itemDelta(item: CashItem, account: BalanceAccount): number {
  if (item.kind === 'income') return account === 'all' || account === item.account_id ? item.amount : 0;
  if (item.kind === 'expense') return account === 'all' || account === item.account_id ? -item.amount : 0;
  if (account === 'all') return 0;
  if (account === item.account_id) return -item.amount;
  return account === item.to_account_id ? item.amount : 0;
}

function ordinal(n: number): string {
  const s = n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] ?? 'th';
  return `${n}${s}`;
}

function every(interval: number, unit: string): string {
  return interval === 1 ? `Every ${unit}` : `Every ${interval} ${unit}s`;
}

/** Human-readable repeat rule, e.g. "Every month on the 25th, from 25 Dec 2026". */
export function recurrenceSummary(
  flow: Pick<CashFlowInput, 'recurrence' | 'interval' | 'start_date' | 'end_date'>,
): string {
  if (!flow.start_date) return '';
  const start = fromIso(flow.start_date);
  const date = (iso: string) =>
    fromIso(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  const interval = Math.max(1, Number(flow.interval) || 1);

  let rule: string;
  switch (flow.recurrence) {
    case 'once':
      return `Once on ${date(flow.start_date)}`;
    case 'daily':
      rule = every(interval, 'day');
      break;
    case 'weekly':
      rule = `${every(interval, 'week')} on ${start.toLocaleDateString(undefined, { weekday: 'long' })}`;
      break;
    case 'monthly':
      rule = `${every(interval, 'month')} on the ${start.getDate() === 31 ? 'last day' : ordinal(start.getDate())}`;
      break;
    case 'yearly':
      rule = `${every(interval, 'year')} on ${start.toLocaleDateString(undefined, { day: 'numeric', month: 'long' })}`;
      break;
  }
  rule += `, from ${date(flow.start_date)}`;
  if (flow.end_date) rule += ` until ${date(flow.end_date)}`;
  return rule;
}

/** Average amount per month of a rule (one-off items count as 0). */
export function monthlyEquivalent(flow: Pick<CashFlowInput, 'recurrence' | 'interval' | 'amount'>): number {
  const perYear: Record<string, number> = { daily: 365.25, weekly: 52.18, monthly: 12, yearly: 1, once: 0 };
  return (flow.amount * perYear[flow.recurrence]) / 12 / Math.max(1, flow.interval);
}
