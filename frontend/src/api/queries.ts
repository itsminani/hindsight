/**
 * Data hooks (TanStack Query) on top of the typed client. Pages call these instead of fetching
 * by hand: caching, loading/error states, refetching and polling all come from the library.
 */
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, type Problem } from "./client";

/** An API error carrying the contract's Problem body, so screens can show its message. */
export class ApiProblem extends Error {
  constructor(readonly problem: Partial<Problem>) {
    super(problem.detail ?? problem.title ?? "Request failed");
  }
}

/** openapi-fetch returns { data } or { error }; queries want data or a thrown error. */
export function unwrap<T>(result: { data?: T; error?: unknown }): T {
  if (result.data !== undefined) return result.data;
  throw new ApiProblem((result.error ?? {}) as Partial<Problem>);
}

/** Query keys in one place, so mutations know what to refresh. */
export const keys = {
  plan: ["plan"] as const,
  portfolios: ["portfolios"] as const,
  portfolio: (id: string) => ["portfolios", id] as const,
  // Under "portfolios", so adding a lot (which refreshes every portfolio query) refreshes the value too.
  valuation: (id: string) => ["portfolios", id, "valuation"] as const,
  reports: ["reports"] as const,
  report: (id: string) => ["reports", id] as const,
  tiingoKey: ["me", "tiingo-key"] as const,
};

/** The caller's plan and credits. */
export function usePlan() {
  return useQuery({ queryKey: keys.plan, queryFn: async () => unwrap(await api.GET("/plans/me")) });
}

/** Whether the caller saved their own Tiingo key, and where their prices come from. */
export function useTiingoKey() {
  return useQuery({
    queryKey: keys.tiingoKey,
    queryFn: async () => unwrap(await api.GET("/me/tiingo-key")),
  });
}

/** The caller's portfolios with their positions. */
export function usePortfolios() {
  return useQuery({
    queryKey: keys.portfolios,
    queryFn: async () => unwrap(await api.GET("/portfolios")).items,
  });
}

/** One portfolio (404 if it is not the caller's). */
export function usePortfolio(portfolioId: string) {
  return useQuery({
    queryKey: keys.portfolio(portfolioId),
    queryFn: async () =>
      unwrap(await api.GET("/portfolios/{portfolioId}", { params: { path: { portfolioId } } })),
  });
}

/** What a portfolio cost, is worth now, and its weekly value (free, no credits). */
export function useValuation(portfolioId: string) {
  return useQuery({
    queryKey: keys.valuation(portfolioId),
    queryFn: async () =>
      unwrap(await api.GET("/portfolios/{portfolioId}/valuation", { params: { path: { portfolioId } } })),
  });
}

/** The caller's reports, newest first. Refreshes every 5 s while one of them is still pending. */
export function useReports() {
  return useQuery({
    queryKey: keys.reports,
    queryFn: async () => unwrap(await api.GET("/hindsight-reports")).items,
    refetchInterval: (query) => (query.state.data?.some((r) => r.status === "pending") ? 5000 : false),
  });
}

/**
 * One report. While it is pending, poll with backoff: 2 s, 4 s, 8 s, then every 15 s.
 * Done or failed reports never change again, so polling stops.
 */
export function useReport(reportId: string) {
  return useQuery({
    queryKey: keys.report(reportId),
    queryFn: async () =>
      unwrap(await api.GET("/hindsight-reports/{reportId}", { params: { path: { reportId } } })),
    refetchInterval: (query) =>
      query.state.data?.status === "pending"
        ? Math.min(2000 * 2 ** Math.max(query.state.dataUpdateCount - 1, 0), 15000)
        : false,
  });
}

/** Weekly closes for a ticker since a date (for the report charts). Prices don't change often. */
export function usePriceHistory(ticker: string, from: string) {
  return useQuery({
    queryKey: ["prices", ticker, from],
    queryFn: async () =>
      unwrap(await api.GET("/tickers/{ticker}/prices", { params: { path: { ticker }, query: { from } } })),
    staleTime: 60 * 60 * 1000,
  });
}

/** `value`, but only after it has stopped changing for `ms` (so typing doesn't fire a request per key). */
export function useDebounced<T>(value: T, ms = 400): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

/** What a lot would cost and be worth (nothing is saved). Only asks once the inputs make sense. */
export function useLotPreview(lot: {
  ticker: string;
  shares: number;
  buyDate: string;
  sellDate: string | null;
}) {
  const ready = /^[A-Z][A-Z0-9.]{0,9}$/.test(lot.ticker) && lot.shares >= 1 && Boolean(lot.buyDate);
  return useQuery({
    queryKey: ["lot-preview", lot],
    enabled: ready,
    retry: false, // a 404 (unknown ticker) won't fix itself
    staleTime: 60 * 60 * 1000,
    queryFn: async () =>
      unwrap(
        await api.GET("/tickers/{ticker}/lot-value", {
          params: {
            path: { ticker: lot.ticker },
            query: {
              shares: lot.shares,
              buyDate: lot.buyDate,
              ...(lot.sellDate ? { sellDate: lot.sellDate } : {}),
            },
          },
        }),
      ),
  });
}
