import { Routes } from '@angular/router';

export const routes: Routes = [
  {
    path: '',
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
        path: 'near-lows',
        title: 'Near 1-year low · Planner',
        loadComponent: () => import('./near-lows/near-lows').then((m) => m.NearLows),
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
