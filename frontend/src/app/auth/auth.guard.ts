import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { AuthService } from './auth.service';

/**
 * Sends people who aren't signed in to the login page, and asks the server whether the signed-in
 * account is registered *before* the calendar is shown. A refused account never sees it.
 */
export const authGuard: CanActivateFn = async () => {
  const auth = inject(AuthService);
  const router = inject(Router);
  if (!auth.enabled) return true;
  if (!auth.allowed) return router.parseUrl('/login');
  if (auth.denied()) return router.parseUrl('/access-denied');

  try {
    await firstValueFrom(inject(HttpClient).get('/api/me'));
  } catch (err) {
    // Only an explicit refusal blocks the page; a server that is down is reported inside the app.
    if (err instanceof HttpErrorResponse && err.status === 403) {
      return router.parseUrl('/access-denied');
    }
  }
  return true;
};
