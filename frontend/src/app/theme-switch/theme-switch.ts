import { Component, inject } from '@angular/core';

import { ThemeMode, ThemeService } from '../core/theme.service';

/** Auto / light / dark selector, shown at the right end of each page's top bar. */
@Component({
  selector: 'app-theme-switch',
  templateUrl: './theme-switch.html',
  styleUrl: './theme-switch.scss',
})
export class ThemeSwitch {
  protected readonly theme = inject(ThemeService);

  protected readonly options: { mode: ThemeMode; icon: string; label: string }[] = [
    { mode: 'auto', icon: '🖥️', label: 'Auto (follow the system)' },
    { mode: 'light', icon: '☀️', label: 'Light' },
    { mode: 'dark', icon: '🌙', label: 'Dark' },
  ];
}
