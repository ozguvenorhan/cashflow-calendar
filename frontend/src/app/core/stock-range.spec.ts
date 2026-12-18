import { describe, expect, it } from 'vitest';

import { Point, rangeStats, reachesBack, sliceYears } from './stock-range';

/** One close per day ending on `last`, going back `days` days. */
function daily(last: string, days: number, price: (i: number) => number): Point[] {
  const end = new Date(`${last}T00:00:00`);
  return Array.from({ length: days }, (_, i) => {
    const d = new Date(end);
    d.setDate(end.getDate() - (days - 1 - i));
    const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    return [iso, price(i)] as Point;
  });
}

describe('rangeStats', () => {
  it('matches the example from the brief: low 50, high 70, now 52', () => {
    const s = rangeStats([['2026-01-01', 60], ['2026-02-01', 50], ['2026-03-01', 70], ['2026-04-01', 52]])!;
    expect([s.low, s.high, s.price]).toEqual([50, 70, 52]);
    expect(s.position).toBeCloseTo(0.1, 10); // 2 / (70 - 50)
    expect(s.aboveLowPct).toBeCloseTo(4, 10);
    expect(s.belowHighPct).toBeCloseTo((52 / 70 - 1) * 100, 10);
    expect([s.lowDate, s.highDate]).toEqual(['2026-02-01', '2026-03-01']);
  });

  it('copes with a flat range and no data', () => {
    expect(rangeStats([['2026-01-01', 5], ['2026-01-02', 5]])!.position).toBe(0);
    expect(rangeStats([])).toBeNull();
  });

  it('keeps the earliest day when the low or high repeats', () => {
    const s = rangeStats([['2026-01-01', 50], ['2026-01-02', 50], ['2026-01-03', 70], ['2026-01-04', 70], ['2026-01-05', 60]])!;
    expect([s.lowDate, s.highDate]).toEqual(['2026-01-01', '2026-01-03']);
  });
});

describe('sliceYears', () => {
  const history = daily('2026-12-11', 1830, (i) => 100 + i); // about five years

  it('keeps only the last N years, ending on the latest close', () => {
    for (const years of [1, 2, 3, 4, 5]) {
      const slice = sliceYears(history, years);
      expect(slice[slice.length - 1]).toEqual(history[history.length - 1]);
      expect(slice.length).toBeGreaterThanOrEqual(years * 365 - 1);
      expect(slice.length).toBeLessThanOrEqual(years * 365);
    }
  });

  it('gives a longer range a lower low, and a different position, when older prices were lower', () => {
    const points: Point[] = [['2022-01-01', 20], ['2025-12-20', 100], ['2026-06-01', 200], ['2026-12-11', 150]];
    const oneYear = rangeStats(sliceYears(points, 1))!; // drops the 2022 close
    const fiveYears = rangeStats(sliceYears(points, 5))!;
    expect([oneYear.low, oneYear.high]).toEqual([100, 200]);
    expect(oneYear.position).toBeCloseTo(0.5, 10);
    expect([fiveYears.low, fiveYears.high]).toEqual([20, 200]);
    expect(fiveYears.position).toBeCloseTo((150 - 20) / 180, 10); // has climbed further in the longer view
  });

  it('returns everything when the history is shorter than the window', () => {
    const recent = daily('2026-12-11', 16, () => 100);
    expect(sliceYears(recent, 3)).toEqual(recent);
    expect(sliceYears([], 1)).toEqual([]);
  });
});

describe('reachesBack', () => {
  it('is true when prices cover the whole window', () => {
    expect(reachesBack(daily('2026-12-11', 1830, () => 1), 5)).toBe(true);
    expect(reachesBack(daily('2026-12-11', 400, () => 1), 1)).toBe(true);
  });

  it('is false for a recent listing, and for a window longer than the stored history', () => {
    expect(reachesBack(daily('2026-12-11', 16, () => 1), 1)).toBe(false); // listed three weeks ago
    expect(reachesBack(daily('2026-12-11', 400, () => 1), 3)).toBe(false);
    expect(reachesBack([], 1)).toBe(false);
  });
});
