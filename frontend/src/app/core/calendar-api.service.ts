import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import {
  Account,
  AccountInput,
  CalendarEvent,
  CalendarEventInput,
  CashDay,
  CashFlow,
  CashFlowInput,
  DayNote,
} from './models';

@Injectable({ providedIn: 'root' })
export class CalendarApiService {
  private readonly http = inject(HttpClient);
  private readonly base = '/api';

  getEvents(start: string, end: string): Observable<CalendarEvent[]> {
    return this.http.get<CalendarEvent[]>(`${this.base}/events`, { params: { start, end } });
  }

  createEvent(event: CalendarEventInput): Observable<CalendarEvent> {
    return this.http.post<CalendarEvent>(`${this.base}/events`, event);
  }

  updateEvent(id: number, event: CalendarEventInput): Observable<CalendarEvent> {
    return this.http.put<CalendarEvent>(`${this.base}/events/${id}`, event);
  }

  deleteEvent(id: number): Observable<void> {
    return this.http.delete<void>(`${this.base}/events/${id}`);
  }

  getNotes(start: string, end: string): Observable<DayNote[]> {
    return this.http.get<DayNote[]>(`${this.base}/notes`, { params: { start, end } });
  }

  saveNote(date: string, content: string): Observable<DayNote | null> {
    return this.http.put<DayNote | null>(`${this.base}/notes/${date}`, { content });
  }

  getAccounts(): Observable<Account[]> {
    return this.http.get<Account[]>(`${this.base}/accounts`);
  }

  createAccount(account: AccountInput): Observable<Account> {
    return this.http.post<Account>(`${this.base}/accounts`, account);
  }

  updateAccount(id: number, account: AccountInput): Observable<Account> {
    return this.http.put<Account>(`${this.base}/accounts/${id}`, account);
  }

  deleteAccount(id: number): Observable<void> {
    return this.http.delete<void>(`${this.base}/accounts/${id}`);
  }

  getFlows(): Observable<CashFlow[]> {
    return this.http.get<CashFlow[]>(`${this.base}/cash-flows`);
  }

  createFlow(flow: CashFlowInput): Observable<CashFlow> {
    return this.http.post<CashFlow>(`${this.base}/cash-flows`, flow);
  }

  updateFlow(id: number, flow: CashFlowInput): Observable<CashFlow> {
    return this.http.put<CashFlow>(`${this.base}/cash-flows/${id}`, flow);
  }

  deleteFlow(id: number): Observable<void> {
    return this.http.delete<void>(`${this.base}/cash-flows/${id}`);
  }

  getCashDays(start: string, end: string): Observable<CashDay[]> {
    return this.http.get<CashDay[]>(`${this.base}/cashflow/days`, { params: { start, end } });
  }
}
