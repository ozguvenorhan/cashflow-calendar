import { Component, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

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
  protected readonly collapsed = signal(Shell.initialCollapsed());

  protected readonly items: NavItem[] = [
    { path: '/stocks', label: 'Stocks', icon: '📈', exact: false },
    { path: '/near-lows', label: 'Near 1-year low', icon: '📉', exact: false },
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
}
