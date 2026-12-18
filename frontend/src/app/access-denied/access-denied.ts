import { Component, OnDestroy, inject, signal } from '@angular/core';
import { Router } from '@angular/router';

import { AuthService } from '../auth/auth.service';

const SECONDS = 6;

/** Shown to a signed-in account the server refused. Signs out automatically after a short wait. */
@Component({
  selector: 'app-access-denied',
  templateUrl: './access-denied.html',
  styleUrl: '../login/login.scss',
})
export class AccessDenied implements OnDestroy {
  protected readonly auth = inject(AuthService);
  protected readonly message = this.auth.denied() ?? this.auth.peekNotice();
  protected readonly seconds = signal(SECONDS);
  private timer: ReturnType<typeof setInterval> | undefined;

  constructor() {
    if (!this.message) {
      // Nothing was refused (e.g. someone typed this address): go to the app instead.
      void inject(Router).navigate(['/'], { replaceUrl: true });
      return;
    }
    this.timer = setInterval(() => {
      this.seconds.update((s) => s - 1);
      if (this.seconds() <= 0) this.signOut();
    }, 1000);
  }

  protected signOut(): void {
    clearInterval(this.timer);
    this.auth.signOut();
  }

  ngOnDestroy(): void {
    clearInterval(this.timer);
  }
}
