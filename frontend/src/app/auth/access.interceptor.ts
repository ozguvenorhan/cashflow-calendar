import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, throwError } from 'rxjs';

import { AuthService } from './auth.service';

/** If the server ever refuses the signed-in account (e.g. it was removed mid-session), sign out. */
export const accessDeniedInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(AuthService);
  return next(req).pipe(
    catchError((err) => {
      if (auth.enabled && err instanceof HttpErrorResponse && err.status === 403 && req.url.startsWith('/api/')) {
        const detail = err.error?.detail;
        auth.deny(typeof detail === 'string' ? detail : 'This account is not allowed to use this app.');
      }
      return throwError(() => err);
    }),
  );
};
