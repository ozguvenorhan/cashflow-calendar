import { Component, DestroyRef, OnInit, inject, input, output } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import {
  AbstractControl,
  NonNullableFormBuilder,
  ReactiveFormsModule,
  ValidationErrors,
  Validators,
} from '@angular/forms';

import { CalendarStore } from '../core/calendar-store';
import { todayIso } from '../core/date-utils';
import { CashFlow, CashFlowInput, EVENT_COLORS, FLOW_COLORS, FlowKind, Recurrence } from '../core/models';
import { recurrenceSummary } from '../core/money';
import { money, notBlank, wholeNumber } from './validators';

export interface FlowSave {
  id?: number;
  input: CashFlowInput;
}

const NAME_HINTS: Record<FlowKind, string> = {
  income: 'e.g. Salary',
  expense: 'e.g. Preschool fee, Groceries',
  transfer: 'e.g. Monthly savings',
};

const UNIT: Record<Exclude<Recurrence, 'once'>, string> = {
  daily: 'day(s)',
  weekly: 'week(s)',
  monthly: 'month(s)',
  yearly: 'year(s)',
};

/** Create or edit one income, expense, or transfer rule. */
@Component({
  selector: 'app-flow-form',
  imports: [ReactiveFormsModule],
  templateUrl: './flow-form.html',
  styleUrl: './cashflow-dialog.scss',
})
export class FlowForm implements OnInit {
  protected readonly store = inject(CalendarStore);
  private readonly fb = inject(NonNullableFormBuilder);

  readonly flow = input<CashFlow | null>(null);
  readonly preset = input<Partial<CashFlowInput> | null>(null);
  readonly saving = input(false);
  readonly error = input<string | null>(null);

  readonly saved = output<FlowSave>();
  readonly deleted = output<number>();
  readonly cancelled = output<void>();

  protected readonly kinds: { value: FlowKind; label: string }[] = [
    { value: 'income', label: 'Income' },
    { value: 'expense', label: 'Expense' },
    { value: 'transfer', label: 'Move money' },
  ];
  protected readonly recurrences: { value: Recurrence; label: string }[] = [
    { value: 'once', label: 'Once' },
    { value: 'daily', label: 'Daily' },
    { value: 'weekly', label: 'Weekly' },
    { value: 'monthly', label: 'Monthly' },
    { value: 'yearly', label: 'Yearly' },
  ];
  protected readonly nameHints = NAME_HINTS;
  protected readonly markerColors = EVENT_COLORS;

  protected readonly form = this.fb.group(
    {
      kind: this.fb.control<FlowKind>('income'),
      name: ['', [Validators.required, notBlank, Validators.maxLength(150)]],
      amount: this.fb.control<number | null>(null, [Validators.required, Validators.min(0.01), money]),
      account_id: this.fb.control<number | null>(null, Validators.required),
      to_account_id: this.fb.control<number | null>(null),
      recurrence: this.fb.control<Recurrence>('monthly'),
      interval: [1, [Validators.required, wholeNumber, Validators.min(1), Validators.max(366)]],
      start_date: [todayIso(), Validators.required],
      end_date: [''],
      marker_color: [''],
      note: [''],
    },
    { validators: [transferAccountsValid, endAfterStart] },
  );

  constructor() {
    // Every/Ends don't apply to one-off items: disable them so a hidden invalid value can't
    // block Save without any visible message.
    this.form.controls.recurrence.valueChanges
      .pipe(takeUntilDestroyed(inject(DestroyRef)))
      .subscribe((r) => this.syncRepeatControls(r));
  }

  ngOnInit(): void {
    this.init();
    this.syncRepeatControls(this.form.controls.recurrence.value);
  }

  private syncRepeatControls(recurrence: Recurrence): void {
    for (const control of [this.form.controls.interval, this.form.controls.end_date]) {
      if (recurrence === 'once') control.disable({ emitEvent: false });
      else control.enable({ emitEvent: false });
    }
  }

  /** A transfer can't start before both accounts exist (the server refuses it too). */
  protected get transferDateError(): string | null {
    const v = this.form.getRawValue();
    if (v.kind !== 'transfer' || !v.start_date) return null;
    for (const id of [v.account_id, v.to_account_id]) {
      const account = this.store.accounts().find((a) => a.id === id);
      if (account && v.start_date < account.opening_date) {
        return `'${account.name}' starts on ${account.opening_date}; pick that date or later.`;
      }
    }
    return null;
  }

  private init(): void {
    const accounts = this.store.accounts();
    const budget = accounts.find((a) => a.kind === 'budget') ?? accounts[0];
    const other = accounts.find((a) => a.id !== budget?.id);
    const flow = this.flow();
    if (flow) {
      this.form.patchValue({ ...flow, end_date: flow.end_date ?? '' });
      return;
    }
    const preset = this.preset() ?? {};
    this.form.patchValue({
      account_id: budget?.id ?? null,
      to_account_id: preset.kind === 'transfer' ? (other?.id ?? null) : null,
      ...preset,
      end_date: preset.end_date ?? '',
    });
  }

  protected get kind(): FlowKind {
    return this.form.controls.kind.value;
  }

  protected get unitLabel(): string {
    const recurrence = this.form.controls.recurrence.value;
    return recurrence === 'once' ? '' : UNIT[recurrence];
  }

  protected get summary(): string {
    const v = this.form.getRawValue();
    return recurrenceSummary({ ...v, end_date: v.end_date || null });
  }

  /** Clicking the chosen colour again clears it. */
  protected pickMarker(color: string): void {
    const control = this.form.controls.marker_color;
    control.setValue(control.value === color ? '' : color);
  }

  protected setKind(kind: FlowKind): void {
    this.form.controls.kind.setValue(kind);
    if (kind === 'transfer' && this.form.controls.to_account_id.value === null) {
      const from = this.form.controls.account_id.value;
      const other = this.store.accounts().find((a) => a.id !== from);
      this.form.controls.to_account_id.setValue(other?.id ?? null);
    }
  }

  protected submit(): void {
    if (this.form.invalid || this.transferDateError) {
      this.form.markAllAsTouched();
      return;
    }
    const v = this.form.getRawValue();
    const once = v.recurrence === 'once';
    this.saved.emit({
      id: this.flow()?.id,
      input: {
        name: v.name.trim(),
        kind: v.kind,
        amount: Number(v.amount),
        account_id: v.account_id!,
        to_account_id: v.kind === 'transfer' ? v.to_account_id : null,
        recurrence: v.recurrence,
        interval: once ? 1 : Number(v.interval),
        start_date: v.start_date,
        end_date: once || !v.end_date ? null : v.end_date,
        color: FLOW_COLORS[v.kind],
        marker_color: v.marker_color,
        note: v.note,
      },
    });
  }

  protected remove(): void {
    const flow = this.flow();
    if (flow && confirm(`Delete "${flow.name}"? This removes every occurrence.`)) {
      this.deleted.emit(flow.id);
    }
  }
}

function transferAccountsValid(group: AbstractControl): ValidationErrors | null {
  const { kind, account_id, to_account_id } = group.value;
  if (kind !== 'transfer') return null;
  if (to_account_id === null || to_account_id === undefined) return { transferTarget: true };
  return Number(to_account_id) === Number(account_id) ? { sameAccount: true } : null;
}

function endAfterStart(group: AbstractControl): ValidationErrors | null {
  const { recurrence, start_date, end_date } = group.value;
  return recurrence !== 'once' && end_date && start_date && end_date < start_date
    ? { endBeforeStart: true }
    : null;
}
