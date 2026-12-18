import { fromIso } from './date-utils';

// Prices are in US dollars whatever the viewer's locale, so these are fixed to en-US.
const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const usdWhole = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });
const usdCompact = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  notation: 'compact',
  maximumFractionDigits: 1,
});

export function formatUsd(n: number): string {
  return usd.format(n);
}

export function formatUsdWhole(n: number): string {
  return usdWhole.format(n);
}

/** $4.9T, $412.3B. */
export function formatCap(n: number | null): string {
  return n ? usdCompact.format(n) : '—';
}

export function formatPct(n: number, digits = 1): string {
  return `${n.toFixed(digits)}%`;
}

export function formatSignedPct(n: number, digits = 1): string {
  const sign = n > 0 ? '+' : n < 0 ? '−' : '';
  return `${sign}${Math.abs(n).toFixed(digits)}%`;
}

export function formatSignedUsd(n: number): string {
  const sign = n > 0 ? '+' : n < 0 ? '−' : '';
  return `${sign}${usd.format(Math.abs(n))}`;
}

/** "11 Dec 2026". */
export function formatDay(iso: string | null): string {
  return iso
    ? fromIso(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
    : '';
}

/** "11 Dec". */
export function formatDayShort(iso: string | null): string {
  return iso ? fromIso(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : '';
}
