import { HttpClient } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';

export type ThemeMode = 'auto' | 'light' | 'dark';

const isMode = (value: unknown): value is ThemeMode =>
  value === 'auto' || value === 'light' || value === 'dark';

/**
 * Auto follows the OS; light/dark override it. The choice belongs to the signed-in account (kept
 * on the server); localStorage only remembers it so the page doesn't flash before it is loaded.
 */
@Injectable({ providedIn: 'root' })
export class ThemeService {
  private readonly http = inject(HttpClient);
  readonly mode = signal<ThemeMode>(ThemeService.cached());

  /** Fetch the account's saved choice (once the user is signed in). */
  load(): void {
    this.http.get<{ theme: string }>('/api/settings').subscribe({
      next: ({ theme }) => {
        if (isMode(theme)) this.apply(theme);
      },
      error: () => {}, // keep the cached choice
    });
  }

  set(mode: ThemeMode): void {
    this.apply(mode);
    this.http.put('/api/settings', { theme: mode }).subscribe({ error: () => {} });
  }

  private apply(mode: ThemeMode): void {
    this.mode.set(mode);
    if (mode === 'auto') delete document.documentElement.dataset['theme'];
    else document.documentElement.dataset['theme'] = mode;
    try {
      if (mode === 'auto') localStorage.removeItem('theme');
      else localStorage.setItem('theme', mode);
    } catch {}
  }

  private static cached(): ThemeMode {
    try {
      const value = localStorage.getItem('theme');
      if (value === 'light' || value === 'dark') return value;
    } catch {}
    return 'auto';
  }
}
