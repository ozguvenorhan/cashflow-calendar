import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';

import { AuthService } from '../auth/auth.service';

@Component({
  selector: 'app-login',
  templateUrl: './login.html',
  styleUrl: './login.scss',
})
export class Login {
  protected readonly auth = inject(AuthService);
  /** Why the previous sign-in was refused, if it was. */
  protected readonly notice = this.auth.takeNotice();

  constructor() {
    // Already signed in (or sign-in isn't configured): nothing to do here.
    if (this.auth.allowed) inject(Router).navigate(['/'], { replaceUrl: true });
  }
}
