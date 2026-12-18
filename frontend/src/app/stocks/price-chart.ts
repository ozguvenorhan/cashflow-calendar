import { Component, DestroyRef, ElementRef, afterNextRender, computed, inject, input, signal } from '@angular/core';

import { fromIso } from '../core/date-utils';
import { formatDay, formatSignedPct, formatUsd } from '../core/stock-format';

const MARGIN = { top: 18, right: 16, bottom: 26, left: 54 };
const DAY = 86_400_000;

interface Tick {
  pos: number;
  label: string;
  anchor?: 'start' | 'middle' | 'end';
}

interface Plotted {
  x: number;
  y: number;
  date: string;
  value: number;
}

/** Evenly spaced round numbers covering [min, max]. */
function niceTicks(min: number, max: number, count: number): number[] {
  const span = max - min || Math.abs(max) * 0.1 || 1;
  const raw = span / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const norm = raw / magnitude;
  const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10) * magnitude;
  const ticks: number[] = [];
  for (let v = Math.floor(min / step) * step; ; v += step) {
    ticks.push(Math.round(v * 1e8) / 1e8);
    if (v >= max) break;
  }
  return ticks;
}

/** One line of closing prices over time, with its low and high marked and a hover readout. */
@Component({
  selector: 'app-price-chart',
  templateUrl: './price-chart.html',
  styleUrl: './price-chart.scss',
})
export class PriceChart {
  /** [ISO date, closing price], oldest first. */
  readonly points = input.required<[string, number][]>();
  readonly height = input(230);
  /** What the series is, for screen readers ("NVIDIA closing price"). */
  readonly label = input('Closing price');

  protected readonly margin = MARGIN;
  protected readonly width = signal(0);
  protected readonly active = signal<number | null>(null);

  constructor() {
    const host: HTMLElement = inject(ElementRef).nativeElement;
    const destroyRef = inject(DestroyRef);
    afterNextRender(() => {
      this.width.set(Math.floor(host.clientWidth));
      const observer = new ResizeObserver(() => this.width.set(Math.floor(host.clientWidth)));
      observer.observe(host);
      destroyRef.onDestroy(() => observer.disconnect());
    });
  }

  protected readonly plot = computed(() => {
    const w = this.width();
    const h = this.height();
    const pts = this.points();
    if (w < 140 || pts.length < 2) return null;

    const times = pts.map(([d]) => fromIso(d).getTime());
    const values = pts.map(([, v]) => v);
    const [t0, t1] = [times[0], times[times.length - 1]];
    const yTicks = niceTicks(Math.min(...values), Math.max(...values), 4);
    const [yMin, yMax] = [yTicks[0], yTicks[yTicks.length - 1]];
    const right = w - MARGIN.right;
    const bottom = h - MARGIN.bottom;

    const x = (t: number) => MARGIN.left + ((t - t0) / (t1 - t0 || 1)) * (right - MARGIN.left);
    const y = (v: number) => MARGIN.top + (1 - (v - yMin) / (yMax - yMin || 1)) * (bottom - MARGIN.top);

    const plotted: Plotted[] = pts.map(([date, value], i) => ({ x: x(times[i]), y: y(value), date, value }));
    const line = plotted.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join('');
    const last = plotted[plotted.length - 1];
    const area = `${line}L${last.x.toFixed(1)} ${bottom}L${plotted[0].x.toFixed(1)} ${bottom}Z`;

    const step = yTicks[1] - yTicks[0];
    const yLabels: Tick[] = yTicks.map((v) => ({
      pos: y(v),
      label: v >= 10_000 ? `$${(v / 1000).toFixed(0)}K` : `$${v.toFixed(step < 1 ? 2 : 0)}`,
    }));

    const lowIndex = values.indexOf(Math.min(...values));
    const highIndex = values.indexOf(Math.max(...values));
    return {
      plotted,
      line,
      area,
      yLabels,
      xLabels: this.timeTicks(t0, t1, x, right - MARGIN.left),
      low: plotted[lowIndex],
      high: plotted[highIndex],
      right,
      bottom,
    };
  });

  protected readonly hover = computed(() => {
    const p = this.plot();
    const i = this.active();
    if (!p || i === null) return null;
    const point = p.plotted[i];
    const prev = p.plotted[i - 1];
    return {
      ...point,
      title: formatDay(point.date),
      change: prev ? formatSignedPct((point.value / prev.value - 1) * 100, 2) : null,
      // keep the readout inside the chart
      left: Math.min(Math.max(point.x, 78), this.width() - 78),
    };
  });

  protected readonly summary = computed(() => {
    const pts = this.points();
    if (pts.length < 2) return `${this.label()}: not enough history`;
    const values = pts.map(([, v]) => v);
    return (
      `${this.label()} from ${formatDay(pts[0][0])} to ${formatDay(pts[pts.length - 1][0])}: ` +
      `low ${formatUsd(Math.min(...values))}, high ${formatUsd(Math.max(...values))}, ` +
      `latest ${formatUsd(values[values.length - 1])}`
    );
  });

  protected fmt(n: number): string {
    return formatUsd(n);
  }

  protected move(event: PointerEvent): void {
    const p = this.plot();
    if (!p) return;
    const box = (event.currentTarget as SVGElement).getBoundingClientRect();
    const px = event.clientX - box.left;
    let best = 0;
    for (let i = 1; i < p.plotted.length; i++) {
      if (Math.abs(p.plotted[i].x - px) < Math.abs(p.plotted[best].x - px)) best = i;
    }
    this.active.set(best);
  }

  protected key(event: KeyboardEvent): void {
    const p = this.plot();
    if (!p) return;
    const last = p.plotted.length - 1;
    const now = this.active() ?? last;
    const next =
      event.key === 'ArrowLeft' ? now - 1
      : event.key === 'ArrowRight' ? now + 1
      : event.key === 'Home' ? 0
      : event.key === 'End' ? last
      : null;
    if (next === null) return;
    event.preventDefault();
    this.active.set(Math.min(Math.max(next, 0), last));
  }

  protected focused(): void {
    const p = this.plot();
    if (p && this.active() === null) this.active.set(p.plotted.length - 1);
  }

  /** Month starts for long spans, evenly spaced days for short ones. */
  private timeTicks(t0: number, t1: number, x: (t: number) => number, span: number): Tick[] {
    const room = Math.max(2, Math.floor(span / 84));
    if ((t1 - t0) / DAY > 800) {
      // Three years or more: a tick at the start of each year, labelled with the year.
      const years: number[] = [];
      for (let y = new Date(t0).getFullYear() + 1; new Date(y, 0, 1).getTime() <= t1; y++) years.push(y);
      const every = Math.max(1, Math.ceil(years.length / room));
      return years
        .filter((_, i) => i % every === 0)
        .map((y) => ({ pos: x(new Date(y, 0, 1).getTime()), label: String(y), anchor: 'middle' as const }));
    }
    if ((t1 - t0) / DAY > 150) {
      const starts: number[] = [];
      for (let d = new Date(new Date(t0).getFullYear(), new Date(t0).getMonth() + 1, 1); d.getTime() <= t1; d = new Date(d.getFullYear(), d.getMonth() + 1, 1)) {
        starts.push(d.getTime());
      }
      const every = Math.max(1, Math.ceil(starts.length / room));
      return starts
        .filter((_, i) => i % every === 0)
        .map((t) => {
          const d = new Date(t);
          const month = d.toLocaleDateString('en-GB', { month: 'short' });
          return { pos: x(t), label: d.getMonth() === 0 ? `${month} ${d.getFullYear()}` : month, anchor: 'middle' as const };
        });
    }
    const count = Math.min(room, 5);
    return Array.from({ length: count }, (_, i) => {
      const t = t0 + ((t1 - t0) * i) / (count - 1);
      return {
        pos: x(t),
        label: new Date(t).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }),
        anchor: i === 0 ? ('start' as const) : i === count - 1 ? ('end' as const) : ('middle' as const),
      };
    });
  }
}
