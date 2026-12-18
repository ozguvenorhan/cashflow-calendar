import { Component, computed, input } from '@angular/core';

import { formatDayShort, formatPct, formatUsd } from '../core/stock-format';

/** Where the price sits between its 1-year low and high: a track, a fill up to now, a marker. */
@Component({
  selector: 'app-range-meter',
  templateUrl: './range-meter.html',
  styleUrl: './range-meter.scss',
})
export class RangeMeter {
  readonly low = input.required<number>();
  readonly high = input.required<number>();
  readonly price = input.required<number>();
  readonly lowDate = input<string | null>(null);
  readonly highDate = input<string | null>(null);
  /** 'sm' is for table rows. */
  readonly size = input<'md' | 'sm'>('md');

  /** 0..100 */
  protected readonly percent = computed(() => {
    const span = this.high() - this.low();
    return span > 0 ? Math.min(100, Math.max(0, ((this.price() - this.low()) / span) * 100)) : 0;
  });

  protected readonly description = computed(
    () =>
      `Now ${formatUsd(this.price())}, ${formatPct(this.percent())} of the way from the low ` +
      `${formatUsd(this.low())} to the high ${formatUsd(this.high())}`,
  );

  protected usd(n: number): string {
    return formatUsd(n);
  }

  protected day(iso: string | null): string {
    return formatDayShort(iso);
  }
}
