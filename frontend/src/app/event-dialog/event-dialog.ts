import { Component, OnInit, inject, input, output } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';

import { CalendarEvent, CalendarEventInput, DateRange, EVENT_COLORS } from '../core/models';

export interface EventSave {
  id?: number;
  input: CalendarEventInput;
}

@Component({
  selector: 'app-event-dialog',
  imports: [ReactiveFormsModule],
  templateUrl: './event-dialog.html',
  styleUrl: './event-dialog.scss',
  host: { '(document:keydown.escape)': 'closed.emit()' },
})
export class EventDialog implements OnInit {
  private readonly fb = inject(NonNullableFormBuilder);

  /** Event being edited; null when creating a new one for `range`. */
  readonly event = input<CalendarEvent | null>(null);
  readonly range = input<DateRange | null>(null);

  readonly saved = output<EventSave>();
  readonly deleted = output<number>();
  readonly closed = output<void>();

  protected readonly colors = EVENT_COLORS;

  protected readonly form = this.fb.group({
    title: ['', [Validators.required, Validators.maxLength(200)]],
    description: [''],
    start_date: ['', Validators.required],
    end_date: ['', Validators.required],
    all_day: [true],
    start_time: ['09:00'],
    end_time: ['10:00'],
    color: [EVENT_COLORS[0]],
    completed: [false],
  });

  ngOnInit(): void {
    const e = this.event();
    if (e) {
      this.form.patchValue({
        ...e,
        start_time: e.start_time ?? '09:00',
        end_time: e.end_time ?? '10:00',
      });
    } else {
      const r = this.range();
      if (r) this.form.patchValue({ start_date: r.start, end_date: r.end });
    }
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
