import { Injectable, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { MsalService } from '@azure/msal-angular';

import { SCOPE, authEnabled } from './auth.config';

export interface SignedInUser {
  name: string;
  email: string;
}

const NOTICE_KEY = 'planner.denied';

/** Thin wrapper over MSAL so the rest of the app doesn't care whether sign-in is configured. */
@Injectable({ providedIn: 'root' })
export class AuthService {
  // MSAL is only provided when sign-in is configured.
  private readonly msal = inject(MsalService, { optional: true });
  private readonly router = inject(Router);

  readonly enabled = authEnabled && !!this.msal;
  readonly user = signal<SignedInUser | null>(this.readUser());
  /** Why this account was refused (set when the server says it isn't registered). */
  readonly denied = signal<string | null>(null);

  /** True when no sign-in is needed, or someone is signed in. */
  get allowed(): boolean {
    return !this.enabled || this.user() !== null;
  }

  signIn(): void {
    // Always show Microsoft's account picker. Without it Microsoft silently reuses the account
    // from its own browser session, so you could never sign in as someone else.
    this.msal?.loginRedirect({ scopes: [SCOPE], prompt: 'select_account' });
  }

  signOut(): void {
    const account = this.msal?.instance.getActiveAccount() ?? undefined;
    this.msal?.logoutRedirect({ account });
  }

  /** The server refused this account: show the access-denied screen, which signs out. */
  deny(message: string): void {
    if (this.denied()) return;
    this.denied.set(message);
    try {
      sessionStorage.setItem(NOTICE_KEY, message);
    } catch {
      // the message is also kept in memory
    }
    void this.router.navigateByUrl('/access-denied', { replaceUrl: true });
  }

  /** The sign-in can't be renewed quietly: go to the login page without reloading the app. */
  sessionExpired(): void {
    if (!this.user()) return;
    this.user.set(null);
    try {
      sessionStorage.setItem(NOTICE_KEY, 'Your session expired. Please sign in again.');
    } catch {
      // the login page just won't explain why
    }
    void this.router.navigateByUrl('/login', { replaceUrl: true });
  }

  /** The reason for a refusal, if one is pending, without clearing it. */
  peekNotice(): string | null {
    try {
      return sessionStorage.getItem(NOTICE_KEY);
    } catch {
      return null;
    }
  }

  /** The reason the last sign-in was refused; shown once on the login page, then forgotten. */
  takeNotice(): string | null {
    const message = this.peekNotice();
    try {
      sessionStorage.removeItem(NOTICE_KEY);
    } catch {
      // ignore
    }
    return message;
  }

  private readUser(): SignedInUser | null {
    if (!this.msal) return null;
    const accounts = this.msal.instance.getAllAccounts();
    const account = this.msal.instance.getActiveAccount() ?? accounts[0];
    if (!account) return null;
    this.msal.instance.setActiveAccount(account);
    return { name: account.name || account.username, email: account.username };
  }
}
