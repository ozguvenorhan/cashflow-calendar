import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import { Discover, Sale, Sales, SearchHit, Universe, WatchItem, Watchlist } from './stock-models';

export interface HoldingInput {
  shares: number;
  /** Money put in, in USD; null when not known. */
  invested: number | null;
}

export interface SellInput {
  purchased_on: string;
  sold_on: string;
  /** Money paid; null when not known. */
  invested: number | null;
  /** Money received. */
  proceeds: number;
  /** Pay the money into this account; null = don't. */
  account_id: number | null;
}

export interface SaleInput extends SellInput {
  shares: number;
}

@Injectable({ providedIn: 'root' })
export class StocksApiService {
  private readonly http = inject(HttpClient);
  private readonly base = '/api/stocks';

  getWatchlist(): Observable<Watchlist> {
    return this.http.get<Watchlist>(`${this.base}/watchlist`);
  }

  getDiscover(
    minMarketCap: number | null,
    sectors: readonly string[],
    page: number,
    pageSize: number,
    years: number,
    universe: Universe = 'nasdaq100',
    maxMarketCap: number | null = null,
  ): Observable<Discover> {
    let params = new HttpParams()
      .set('page', page)
      .set('page_size', pageSize)
      .set('years', years)
      .set('universe', universe);
    if (minMarketCap) params = params.set('min_market_cap', minMarketCap);
    if (maxMarketCap) params = params.set('max_market_cap', maxMarketCap);
    for (const sector of sectors) params = params.append('sectors', sector); // repeated: any of them
    return this.http.get<Discover>(`${this.base}/discover`, { params });
  }

  /** Forget the waiting times after a failure and start the company list and prices again. */
  retryDownload(universe: Universe): Observable<unknown> {
    return this.http.post(`${this.base}/discover/retry`, {}, { params: { universe } });
  }

  follow(symbol: string): Observable<WatchItem> {
    return this.http.post<WatchItem>(`${this.base}/watchlist`, { symbol });
  }

  /** Follow with a first purchase. */
  followWithHolding(symbol: string, holding: HoldingInput): Observable<WatchItem> {
    return this.http.post<WatchItem>(`${this.base}/watchlist`, {
      symbol,
      shares: String(holding.shares),
      ...(holding.invested === null ? {} : { invested: String(holding.invested) }),
    });
  }

  addHolding(itemId: number, holding: HoldingInput): Observable<WatchItem> {
    return this.http.post<WatchItem>(`${this.base}/watchlist/${itemId}/holdings`, this.body(holding));
  }

  updateHolding(holdingId: number, holding: HoldingInput): Observable<WatchItem> {
    return this.http.put<WatchItem>(`${this.base}/holdings/${holdingId}`, this.body(holding));
  }

  removeHolding(holdingId: number): Observable<void> {
    return this.http.delete<void>(`${this.base}/holdings/${holdingId}`);
  }

  sellHolding(holdingId: number, sale: SellInput): Observable<WatchItem> {
    return this.http.post<WatchItem>(`${this.base}/holdings/${holdingId}/sell`, {
      purchased_on: sale.purchased_on,
      sold_on: sale.sold_on,
      invested: sale.invested === null ? null : String(sale.invested),
      proceeds: String(sale.proceeds),
      account_id: sale.account_id,
    });
  }

  getSales(): Observable<Sales> {
    return this.http.get<Sales>(`${this.base}/sales`);
  }

  updateSale(id: number, sale: SaleInput): Observable<Sale> {
    return this.http.put<Sale>(`${this.base}/sales/${id}`, {
      shares: String(sale.shares),
      purchased_on: sale.purchased_on,
      sold_on: sale.sold_on,
      invested: sale.invested === null ? null : String(sale.invested),
      proceeds: String(sale.proceeds),
      account_id: sale.account_id,
    });
  }

  removeSale(id: number): Observable<void> {
    return this.http.delete<void>(`${this.base}/sales/${id}`);
  }

  private body(h: HoldingInput): { shares: string; invested: string | null } {
    return { shares: String(h.shares), invested: h.invested === null ? null : String(h.invested) };
  }

  remove(id: number): Observable<void> {
    return this.http.delete<void>(`${this.base}/watchlist/${id}`);
  }

  refresh(): Observable<unknown> {
    return this.http.post(`${this.base}/refresh`, {});
  }

  search(q: string): Observable<SearchHit[]> {
    return this.http.get<SearchHit[]>(`${this.base}/search`, { params: { q } });
  }
}
