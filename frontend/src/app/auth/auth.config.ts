import {
  BrowserCacheLocation,
  IPublicClientApplication,
  InteractionType,
  LogLevel,
  PublicClientApplication,
} from '@azure/msal-browser';
import { MsalGuardConfiguration, MsalInterceptorConfiguration } from '@azure/msal-angular';

import { environment } from '../../environments/environment';

const { tenantId, clientId } = environment.azure;

/** Sign-in is on only when both Entra IDs are configured; otherwise the app runs as one local user. */
export const authEnabled = !!tenantId && !!clientId;

/** The API scope exposed by the Entra app registration (same pattern as the NYP app). */
export const SCOPE = `api://${clientId}/access_as_user`;

export function msalInstanceFactory(): IPublicClientApplication {
  return new PublicClientApplication({
    auth: {
      clientId,
      authority: `https://login.microsoftonline.com/${tenantId}`,
      redirectUri: window.location.origin,
      postLogoutRedirectUri: `${window.location.origin}/login`,
    },
    cache: { cacheLocation: BrowserCacheLocation.LocalStorage },
    system: { loggerOptions: { logLevel: LogLevel.Warning, piiLoggingEnabled: false } },
  });
}

export function msalInterceptorConfigFactory(): MsalInterceptorConfiguration {
  // Every call to our own API carries the access token.
  return {
    interactionType: InteractionType.Redirect,
    protectedResourceMap: new Map([['/api/*', [SCOPE]]]),
  };
}

export function msalGuardConfigFactory(): MsalGuardConfiguration {
  return { interactionType: InteractionType.Redirect, loginFailedRoute: '/login' };
}
