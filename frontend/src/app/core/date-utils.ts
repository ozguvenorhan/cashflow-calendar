// All dates are handled as local calendar days and exchanged as 'YYYY-MM-DD' strings,
// which avoids timezone shifts that come with Date.toISOString().

export function toIso(d: Date): string {
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${d.getFullYear()}-${m}-${day}`;
}

export function fromIso(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d);
}

export function addDays(d: Date, n: number): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
}

export function addMonths(d: Date, n: number): Date {
  return new Date(d.getFullYear(), d.getMonth() + n, 1);
}

/** Absolute quarter number (year * 4 + quarter) of the quarter containing d. */
export function quarterIndex(d: Date): number {
  return d.getFullYear() * 4 + Math.floor(d.getMonth() / 3);
}

/** First day of the absolute quarter `q` (see quarterIndex). */
export function quarterStart(q: number): Date {
  return new Date(Math.floor(q / 4), (q % 4) * 3, 1);
}

export function startOfMonth(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), 1);
}

/** Monday-based start of the week containing d. */
export function startOfWeek(d: Date): Date {
  const offset = (d.getDay() + 6) % 7;
  return addDays(d, -offset);
}

export function todayIso(): string {
  return toIso(new Date());
}

/** Number of days from a to b, inclusive (a <= b). */
export function daysBetweenInclusive(a: string, b: string): number {
  const ms = fromIso(b).getTime() - fromIso(a).getTime();
  return Math.round(ms / 86_400_000) + 1;
}

/** Six Monday-first weeks covering the month of `month`. */
export function monthWeeks(month: Date): string[][] {
  const first = startOfWeek(startOfMonth(month));
  return Array.from({ length: 6 }, (_, w) =>
    Array.from({ length: 7 }, (_, i) => toIso(addDays(first, w * 7 + i))),
  );
}

export function orderedRange(a: string, b: string): { start: string; end: string } {
  return a <= b ? { start: a, end: b } : { start: b, end: a };
}

export function formatLong(iso: string): string {
  return fromIso(iso).toLocaleDateString(undefined, {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });
}

export function formatShort(iso: string): string {
  return fromIso(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}
