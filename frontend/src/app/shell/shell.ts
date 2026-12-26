import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

import { AuthService } from '../auth/auth.service';
import { ThemeService } from '../core/theme.service';

interface NavItem {
  path: string;
  label: string;
  icon: string;
  exact: boolean;
}

/** Left menu plus the page next to it. */
@Component({
  selector: 'app-shell',
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './shell.html',
  styleUrl: './shell.scss',
})
export class Shell {
  protected readonly auth = inject(AuthService);

  constructor() {
    inject(ThemeService).load();
  }

  protected readonly collapsed = signal(Shell.initialCollapsed());

  protected readonly items: NavItem[] = [
    { path: '/stocks', label: 'Stocks', icon: '📈', exact: false },
    { path: '/sales', label: 'Sold shares', icon: '💰', exact: true },
    { path: '/near-lows', label: 'Near 1-year low', icon: '📉', exact: true },
    { path: '/near-lows-1b', label: 'Near low · $1B+', icon: '🔎', exact: true },
  ];

  protected toggle(): void {
    this.collapsed.update((value) => !value);
    try {
      localStorage.setItem('menu-collapsed', String(this.collapsed()));
    } catch {}
  }

  private static initialCollapsed(): boolean {
    try {
      const saved = localStorage.getItem('menu-collapsed');
      if (saved !== null) return saved === 'true';
    } catch {}
    return window.innerWidth <= 900;
  }

  protected readonly initials = computed(() => {
    const name = this.auth.user()?.name ?? '';
    return name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0].toUpperCase())
      .join('');
  });
}
