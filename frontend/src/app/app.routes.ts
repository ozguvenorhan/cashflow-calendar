import { Routes } from '@angular/router';

import { authGuard } from './auth/auth.guard';

export const routes: Routes = [
  {
    path: 'login',
    title: 'Sign in · Planner',
    loadComponent: () => import('./login/login').then((m) => m.Login),
  },
  {
    path: 'access-denied',
    title: 'Access denied · Planner',
    loadComponent: () => import('./access-denied/access-denied').then((m) => m.AccessDenied),
  },
  {
    path: '',
    canActivate: [authGuard],
    loadComponent: () => import('./shell/shell').then((m) => m.Shell),
    children: [
      {
        path: '',
        pathMatch: 'full',
        title: 'Planner',
        loadComponent: () => import('./planner/planner').then((m) => m.Planner),
      },
      {
        path: 'stocks',
        title: 'Stocks · Planner',
        loadComponent: () => import('./stocks/stocks').then((m) => m.Stocks),
      },
      {
        path: 'sales',
        title: 'Sold shares · Planner',
        loadComponent: () => import('./sales/sales').then((m) => m.Sales),
      },
      {
        path: 'near-lows',
        title: 'Near 1-year low · Planner',
        loadComponent: () => import('./near-lows/near-lows').then((m) => m.NearLows),
      },
      {
        path: 'near-lows-1b',
        title: 'Near low, $1B+ · Planner',
        data: { universe: 'nasdaq1b' },
        loadComponent: () => import('./near-lows/near-lows').then((m) => m.NearLows),
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
