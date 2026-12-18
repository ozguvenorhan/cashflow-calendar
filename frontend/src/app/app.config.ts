import {
  provideHttpClient,
  withFetch,
  withInterceptors,
} from '@angular/common/http';
import { ApplicationConfig, EnvironmentProviders, Provider, inject, provideAppInitializer, provideBrowserGlobalErrorListeners } from '@angular/core';
import { provideRouter } from '@angular/router';
import {
  MSAL_GUARD_CONFIG,
  MSAL_INSTANCE,
  MsalBroadcastService,
  MsalService,
} from '@azure/msal-angular';
import { catchError, concatMap, firstValueFrom, of, tap } from 'rxjs';

import { routes } from './app.routes';
import { accessDeniedInterceptor } from './auth/access.interceptor';
import { tokenInterceptor } from './auth/token.interceptor';
import {
  authEnabled,
  msalGuardConfigFactory,
  msalInstanceFactory,
} from './auth/auth.config';

// Only wired up when Entra IDs are configured, so the app still runs without them.
const msalProviders: (Provider | EnvironmentProviders)[] = authEnabled
  ? [
      { provide: MSAL_INSTANCE, useFactory: msalInstanceFactory },
      { provide: MSAL_GUARD_CONFIG, useFactory: msalGuardConfigFactory },
      MsalService,
      MsalBroadcastService,
      provideAppInitializer(() => {
        const msal = inject(MsalService);
        // Finish a sign-in redirect before the first route is shown. A failed or cancelled
        // sign-in must not stop the app from starting; the login page is still usable.
        return firstValueFrom(
          msal.initialize().pipe(
            concatMap(() => msal.handleRedirectObservable()),
            // Use the account that just signed in, not an older one still cached in this browser.
            tap((result) => result?.account && msal.instance.setActiveAccount(result.account)),
            catchError((err) => {
              console.error('Sign-in did not complete', err);
              return of(null);
            }),
          ),
        );
      }),
    ]
  : [];

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideRouter(routes),
    provideHttpClient(
      withInterceptors([tokenInterceptor, accessDeniedInterceptor]),
      withFetch(),
    ),
    ...msalProviders,
  ],
};
