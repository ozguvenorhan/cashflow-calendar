import { HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { MsalService } from '@azure/msal-angular';
import { catchError, from, switchMap, throwError } from 'rxjs';

import { SCOPE } from './auth.config';
import { AuthService } from './auth.service';

/**
 * Adds the access token to calls to our API.
 *
 * This replaces MSAL's own interceptor on purpose: when the token can't be renewed quietly
 * (Safari's tracking protection often blocks it, and drops stored sign-ins after a week), that
 * one sends the whole page to Microsoft and back. To the user the site then "refreshes itself".
 * Here the app stays where it is and shows the sign-in page instead.
 */
export const tokenInterceptor: HttpInterceptorFn = (req, next) => {
  const msal = inject(MsalService, { optional: true });
  const auth = inject(AuthService);
  if (!msal || !auth.enabled || !req.url.startsWith('/api/')) return next(req);

  const account = msal.instance.getActiveAccount() ?? msal.instance.getAllAccounts()[0];
  if (!account) {
    auth.sessionExpired();
    return throwError(() => new Error('Not signed in'));
  }
  return from(msal.instance.acquireTokenSilent({ scopes: [SCOPE], account })).pipe(
    catchError((err) => {
      auth.sessionExpired();
      return throwError(() => err);
    }),
    switchMap((result) => next(req.clone({ setHeaders: { Authorization: `Bearer ${result.accessToken}` } }))),
  );
};
