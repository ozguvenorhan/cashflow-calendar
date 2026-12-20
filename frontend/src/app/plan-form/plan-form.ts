import { Component, effect, inject, input, output } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';

import {
  CalendarEvent,
  CalendarEventInput,
  DateRange,
  EVENT_COLORS,
  EventKind,
} from '../core/models';

export interface EventSave {
  id?: number;
  input: CalendarEventInput;
}

/** Create / edit form for a plan, shown in the right-hand panel. */
@Component({
  selector: 'app-plan-form',
  imports: [ReactiveFormsModule],
  templateUrl: './plan-form.html',
  styleUrl: './plan-form.scss',
})
export class PlanForm {
  private readonly fb = inject(NonNullableFormBuilder);

  /** Plan being edited; null when creating a new one for `range`. */
  readonly event = input<CalendarEvent | null>(null);
  readonly range = input<DateRange | null>(null);

  readonly saved = output<EventSave>();
  readonly deleted = output<number>();
  readonly cancelled = output<void>();

  protected readonly colors = EVENT_COLORS;

  protected readonly form = this.fb.group({
    title: ['', [Validators.required, Validators.maxLength(200)]],
    kind: ['reminder' as EventKind],
    description: [''],
    start_date: ['', Validators.required],
    end_date: ['', Validators.required],
    all_day: [true],
    start_time: ['09:00'],
    end_time: ['10:00'],
    color: [EVENT_COLORS[0]],
    completed: [false],
  });

  constructor() {
    // Reload the form whenever another plan or another day is picked in the panel.
    effect(() => {
      const e = this.event();
      const r = this.range();
      this.form.reset();
      if (e) {
        this.form.patchValue({
          ...e,
          start_time: e.start_time ?? '09:00',
          end_time: e.end_time ?? '10:00',
        });
      } else if (r) {
        this.form.patchValue({ start_date: r.start, end_date: r.end });
      }
    });
  }

  protected get rangeInvalid(): boolean {
    const { start_date, end_date } = this.form.getRawValue();
    return !!start_date && !!end_date && end_date < start_date;
  }

  protected submit(): void {
    if (this.form.invalid || this.rangeInvalid) {
      this.form.markAllAsTouched();
      return;
    }
    const v = this.form.getRawValue();
    this.saved.emit({
      id: this.event()?.id,
      input: {
        ...v,
        title: v.title.trim(),
        completed: v.kind === 'action' && v.completed,
        start_time: v.all_day ? null : v.start_time || null,
        end_time: v.all_day ? null : v.end_time || null,
      },
    });
  }

  protected remove(): void {
    const e = this.event();
    if (e && confirm(`Delete "${e.title}"?`)) this.deleted.emit(e.id);
  }
}
