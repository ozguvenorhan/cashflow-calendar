import { Component, OnInit, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';

import { Observable } from 'rxjs';

import { CalendarStore, errorDetail } from '../core/calendar-store';
import { formatShort, todayIso } from '../core/date-utils';
import {
  Account,
  AccountKind,
  CashDialogStart,
  CashFlow,
  CashFlowInput,
  FlowKind,
} from '../core/models';
import { formatMoney, formatSigned, monthlyEquivalent, recurrenceSummary } from '../core/money';
import { FlowForm, FlowSave } from './flow-form';
import { money, notBlank } from './validators';

type Editing =
  | { type: 'flow'; flow: CashFlow | null; preset: Partial<CashFlowInput> | null }
  | { type: 'account'; account: Account | null };

const ACCOUNT_KINDS: { value: AccountKind; label: string }[] = [
  { value: 'budget', label: 'Budget (everyday)' },
  { value: 'savings', label: 'Savings' },
  { value: 'investment', label: 'Stocks / investments' },
];

const GROUPS: { kind: FlowKind; title: string }[] = [
  { kind: 'income', title: 'Income' },
  { kind: 'expense', title: 'Expenses' },
  { kind: 'transfer', title: 'Moving money' },
];

/** Popup to manage income, expenses, transfers, and accounts. */
@Component({
  selector: 'app-cashflow-dialog',
  imports: [FlowForm, ReactiveFormsModule],
  templateUrl: './cashflow-dialog.html',
  styleUrl: './cashflow-dialog.scss',
  host: { '(document:keydown.escape)': 'closed.emit()' },
})
export class CashflowDialog implements OnInit {
  protected readonly store = inject(CalendarStore);
  private readonly fb = inject(NonNullableFormBuilder);

  readonly start = input.required<CashDialogStart>();
  readonly closed = output<void>();

  protected readonly tab = signal<'flows' | 'accounts'>('flows');
  protected readonly editing = signal<Editing | null>(null);
  /** Opened straight into a form (e.g. from the day panel): close when that form is done. */
  private direct = false;
  /** Item to edit as soon as it shows up in the (re)loaded list. */
  private readonly pendingFlowId = signal<number | null>(null);
  /** Server error for the open form; the form stays open so nothing typed is lost. */
  protected readonly formError = signal<string | null>(null);
  protected readonly saving = signal(false);

  protected readonly groups = GROUPS;
  protected readonly accountKinds = ACCOUNT_KINDS;
  protected readonly formatMoney = formatMoney;
  protected readonly formatSigned = formatSigned;
  protected readonly summary = recurrenceSummary;

  protected readonly flowsByKind = computed(() => {
    const byKind: Record<FlowKind, CashFlow[]> = { income: [], expense: [], transfer: [] };
    for (const f of this.store.flows()) byKind[f.kind].push(f);
    return byKind;
  });

  /** Average monthly totals of recurring items, to sanity-check the plan. */
  protected readonly monthly = computed(() => {
    let income = 0;
    let expense = 0;
    const today = todayIso();
    for (const f of this.store.flows()) {
      if (f.end_date && f.end_date < today) continue; // already over
      if (f.kind === 'income') income += monthlyEquivalent(f);
      if (f.kind === 'expense') expense += monthlyEquivalent(f);
    }
    return { income, expense, net: income - expense };
  });

  protected readonly accountForm = this.fb.group({
    name: ['', [Validators.required, notBlank, Validators.maxLength(100)]],
    kind: this.fb.control<AccountKind>('savings'),
    opening_balance: this.fb.control<number>(0, [Validators.required, money]),
    opening_date: [todayIso(), Validators.required],
    shared: this.fb.control<boolean>(false),
  });

  constructor() {
    effect(() => {
      const id = this.pendingFlowId();
      const flow = id === null ? undefined : this.store.flows().find((f) => f.id === id);
      if (!flow) return;
      untracked(() => {
        this.pendingFlowId.set(null);
        this.editing.set({ type: 'flow', flow, preset: null });
      });
    });
  }

  ngOnInit(): void {
    // Always show current data, even if this page was opened before changes elsewhere.
    this.store.reload();
    const { tab, flowId, preset } = this.start();
    this.tab.set(tab);
    if (flowId !== undefined) {
      this.direct = true;
      this.pendingFlowId.set(flowId);
    } else if (preset) {
      this.direct = true;
      this.editing.set({ type: 'flow', flow: null, preset });
    }
  }

  protected accountName(id: number | null): string {
    return this.store.accounts().find((a) => a.id === id)?.name ?? '?';
  }

  protected accountKindLabel(kind: AccountKind): string {
    return ACCOUNT_KINDS.find((k) => k.value === kind)?.label ?? kind;
  }

  protected signedAmount(f: CashFlow): string {
    return f.kind === 'transfer' ? formatMoney(f.amount) : formatSigned(f.kind === 'income' ? f.amount : -f.amount);
  }

  protected openingLabel(a: Account): string {
    return `${formatMoney(a.opening_balance)} on ${formatShort(a.opening_date)}`;
  }

  protected newFlow(kind: FlowKind): void {
    this.formError.set(null);
    this.editing.set({
      type: 'flow',
      flow: null,
      preset: { kind, recurrence: kind === 'transfer' ? 'once' : 'monthly' },
    });
  }

  protected editFlow(flow: CashFlow): void {
    this.formError.set(null);
    this.editing.set({ type: 'flow', flow, preset: null });
  }

  protected onFlowSaved({ id, input }: FlowSave): void {
    this.run(this.store.saveFlow(input, id));
  }

  protected onFlowDeleted(id: number): void {
    this.run(this.store.deleteFlow(id));
  }

  /** Close the form only once the server accepted the change. */
  private run(request: Observable<unknown>): void {
    this.saving.set(true);
    this.formError.set(null);
    request.subscribe({
      next: () => {
        this.saving.set(false);
        this.finishEditing();
      },
      error: (err) => {
        this.saving.set(false);
        this.formError.set(errorDetail(err));
      },
    });
  }

  protected editAccount(account: Account | null): void {
    this.accountForm.reset({
      name: account?.name ?? '',
      kind: account?.kind ?? 'savings',
      opening_balance: account?.opening_balance ?? 0,
      opening_date: account?.opening_date ?? todayIso(),
      shared: account?.shared ?? false,
    });
    // Sharing is one-way and only the creator may do it, so the choice is locked otherwise.
    if (account && (account.shared || !account.owned)) this.accountForm.controls.shared.disable();
    else this.accountForm.controls.shared.enable();
    this.formError.set(null);
    this.editing.set({ type: 'account', account });
  }

  protected saveAccount(account: Account | null): void {
    if (this.accountForm.invalid) {
      this.accountForm.markAllAsTouched();
      return;
    }
    const v = this.accountForm.getRawValue();
    this.run(this.store.saveAccount(
      {
        name: v.name.trim(),
        kind: v.kind,
        opening_balance: Number(v.opening_balance) || 0,
        opening_date: v.opening_date,
        color: account?.color ?? '#2563eb',
        shared: v.shared,
      },
      account?.id,
    ));
  }

  protected deleteAccount(account: Account): void {
    if (confirm(`Delete the account "${account.name}"?`)) {
      this.run(this.store.deleteAccount(account.id));
    }
  }

  protected finishEditing(): void {
    this.formError.set(null);
    if (this.direct) this.closed.emit();
    else this.editing.set(null);
  }
}
