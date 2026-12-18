import { Component, computed, input } from '@angular/core';

const W = 96;
const H = 28;
const PAD = 4;

/** A tiny trend line for table rows: no axes, just the shape and where it ends. */
@Component({
  selector: 'app-sparkline',
  template: `
    @if (shape(); as s) {
      <svg [attr.width]="width" [attr.height]="height" role="img" [attr.aria-label]="label()">
        <path [attr.d]="s.path" />
        <circle [attr.cx]="s.x" [attr.cy]="s.y" r="3.5" />
      </svg>
    }
  `,
  styles: `
    :host {
      display: inline-block;
      line-height: 0;
    }

    path {
      fill: none;
      stroke: var(--viz-series);
      stroke-width: 2;
      stroke-linejoin: round;
      stroke-linecap: round;
    }

    circle {
      fill: var(--viz-series);
      stroke: var(--surface);
      stroke-width: 2;
    }
  `,
})
export class Sparkline {
  readonly values = input.required<number[]>();
  readonly label = input('Price trend over the last year');

  protected readonly width = W;
  protected readonly height = H;

  protected readonly shape = computed(() => {
    const v = this.values();
    if (v.length < 2) return null;
    const min = Math.min(...v);
    const span = Math.max(...v) - min || 1;
    const pts = v.map((value, i) => ({
      x: PAD + (i / (v.length - 1)) * (W - 2 * PAD),
      y: PAD + (1 - (value - min) / span) * (H - 2 * PAD),
    }));
    const last = pts[pts.length - 1];
    return {
      path: pts.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(''),
      x: last.x,
      y: last.y,
    };
  });
}
