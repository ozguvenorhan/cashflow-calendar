import { addDays, fromIso, toIso } from './date-utils';

export const YEAR_DAYS = 365;

export type Point = [string, number];

/** The closes of the last `years` years, up to the latest one (the same window the server uses). */
export function sliceYears(history: Point[], years: number): Point[] {
  if (!history.length) return history;
  const cutoff = toIso(addDays(fromIso(history[history.length - 1][0]), -years * YEAR_DAYS));
  return history.filter(([day]) => day > cutoff);
}

/** True when the prices don't reach back to the start of the window (a recent listing). */
export function reachesBack(history: Point[], years: number): boolean {
  if (!history.length) return false;
  const start = addDays(fromIso(history[history.length - 1][0]), -years * YEAR_DAYS);
  // a few days of slack: the first trading day of a window is rarely the exact calendar day
  return fromIso(history[0][0]) <= addDays(start, 10);
}

export interface RangeStats {
  price: number;
  low: number;
  high: number;
  lowDate: string;
  highDate: string;
  /** 0 = at the low, 1 = at the high. */
  position: number;
  aboveLowPct: number;
  belowHighPct: number;
  days: number;
  firstDay: string;
}

/** Low, high and where the latest price sits between them (for whatever window is passed in). */
export function rangeStats(points: Point[]): RangeStats | null {
  if (!points.length) return null;
  let [lowDate, low] = points[0];
  let [highDate, high] = points[0];
  for (const [day, close] of points) {
    if (close < low) [lowDate, low] = [day, close];
    if (close > high) [highDate, high] = [day, close];
  }
  const price = points[points.length - 1][1];
  return {
    price,
    low,
    high,
    lowDate,
    highDate,
    position: high > low ? (price - low) / (high - low) : 0,
    aboveLowPct: (price / low - 1) * 100,
    belowHighPct: (price / high - 1) * 100,
    days: points.length,
    firstDay: points[0][0],
  };
}
