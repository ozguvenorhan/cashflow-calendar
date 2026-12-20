export type EventKind = 'reminder' | 'action';

export interface CalendarEvent {
  id: number;
  title: string;
  description: string;
  start_date: string; // YYYY-MM-DD
  end_date: string; // YYYY-MM-DD (inclusive)
  all_day: boolean;
  start_time: string | null; // HH:MM
  end_time: string | null;
  color: string;
  completed: boolean;
  /** Reminder: just shown on the calendar. Action item: can be ticked off as done. */
  kind: EventKind;
}

export type CalendarEventInput = Omit<CalendarEvent, 'id'>;

export interface DateRange {
  start: string;
  end: string;
}

export const EVENT_COLORS = [
  '#3b82f6',
  '#10b981',
  '#f59e0b',
  '#ef4444',
  '#8b5cf6',
  '#ec4899',
  '#14b8a6',
  '#64748b',
];

export type AccountKind = 'budget' | 'savings' | 'investment';
export type FlowKind = 'income' | 'expense' | 'transfer';
export type Recurrence = 'once' | 'daily' | 'weekly' | 'monthly' | 'yearly';

export interface Account {
  id: number;
  name: string;
  kind: AccountKind;
  opening_balance: number;
  opening_date: string; // balance at the start of this day
  color: string;
  /** Common: every registered user sees it and its items. Otherwise only its creator does. */
  shared: boolean;
  /** Created by the signed-in user (only they can share a private account). */
  owned: boolean;
}

export type AccountInput = Omit<Account, 'id' | 'owned'>;

export interface CashFlow {
  id: number;
  name: string;
  kind: FlowKind;
  amount: number; // always positive; kind gives the direction
  account_id: number; // income: into; expense: from; transfer: from
  to_account_id: number | null; // transfer destination
  recurrence: Recurrence;
  interval: number;
  start_date: string;
  end_date: string | null;
  color: string;
  /** Optional extra colour: a dot on the calendar days it falls on ("" = none). */
  marker_color: string;
  note: string;
}

export type CashFlowInput = Omit<CashFlow, 'id'>;

export interface CashItem {
  flow_id: number;
  name: string;
  kind: FlowKind;
  amount: number;
  account_id: number;
  to_account_id: number | null;
  color: string;
  marker_color: string;
}

export interface CashDay {
  date: string;
  /** End-of-day balance per account id; null before the account's opening date. */
  balances: Record<string, number | null>;
  /** Amount applied to each account that day (only accounts already open). */
  deltas: Record<string, number>;
  /** Flows that changed at least one open account. */
  items: CashItem[];
}

/** Which account the calendar shows balances for. */
export type BalanceAccount = number | 'all';

/** How the cash-flow dialog opens: on a tab, editing an item, or creating a pre-filled one. */
export interface CashDialogStart {
  tab: 'flows' | 'accounts';
  /** Edit this item; resolved once the freshly loaded list contains it. */
  flowId?: number;
  preset?: Partial<CashFlowInput>;
}

export const FLOW_COLORS: Record<FlowKind, string> = {
  income: '#10b981',
  expense: '#ef4444',
  transfer: '#8b5cf6',
};
