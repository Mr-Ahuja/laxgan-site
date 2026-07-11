/**
 * Persistent watchlist — tickers stored in localStorage.
 *
 * Live prices (LTP + change%) when market is active (Mon-Fri 09:15-15:30 IST).
 * Last session OHLC when market is closed. Quotes polled every 15 s / 60 s.
 */

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../lib/api";

// ── Types ─���───────────────────────────────────────────────────────────────────

interface WatchItem {
  instrument_token: number;
  exchange: string;
  tradingsymbol: string;
  name: string;
  label: string; // "NSE:SBIN"
}

interface SearchResult {
  instrument_token: number;
  exchange: string;
  tradingsymbol: string;
  name: string;
  label: string;
}

interface Quote {
  ltp: number;
  open: number;
  high: number;
  low: number;
  prev_close: number;
  change: number;
  change_pct: number;
}

// ── Helpers ───��───────────────────────────────────────────────────────────────

const STORAGE_KEY = "watchlist_v1";

function loadTickers(): WatchItem[] {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
  } catch {
    return [];
  }
}

function saveTickers(tickers: WatchItem[]) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(tickers));
}

function isMarketActive(): boolean {
  // IST = UTC + 5:30
  const now = new Date();
  const istMs = now.getTime() + 5.5 * 60 * 60 * 1000;
  const ist = new Date(istMs);
  const day = ist.getUTCDay(); // 0=Sun 6=Sat
  if (day === 0 || day === 6) return false;
  const mins = ist.getUTCHours() * 60 + ist.getUTCMinutes();
  return mins >= 9 * 60 + 15 && mins <= 15 * 60 + 30;
}

function fmt(v: number): string {
  return v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

// ── Row ───��──────────────────────────────────��────────────────────────────────

function WatchRow({
  item,
  quote,
  active,
  onRemove,
}: {
  item: WatchItem;
  quote: Quote | undefined;
  active: boolean;
  onRemove: () => void;
}) {
  const ltp = quote?.ltp ?? null;
  const pos = (quote?.change_pct ?? 0) >= 0;

  return (
    <div className="group relative border-b border-line/50 px-3 py-2 hover:bg-surface-hover">
      {/* Line 1: symbol + LTP */}
      <div className="flex items-baseline justify-between gap-1">
        <span className="min-w-0 flex-1 truncate font-mono text-xs font-semibold text-ink">
          {item.tradingsymbol}
        </span>
        <span
          className={`shrink-0 font-mono text-xs font-medium ${
            ltp === null
              ? "text-ink-muted"
              : pos
              ? "text-pos"
              : "text-neg"
          }`}
        >
          {ltp !== null ? fmt(ltp) : "—"}
        </span>
      </div>

      {/* Line 2: exchange + change% (live) or OHLC (closed) */}
      <div className="mt-0.5 flex items-center justify-between gap-1">
        <span className="text-2xs text-ink-muted">{item.exchange}</span>
        {active && quote ? (
          <span className={`text-2xs font-medium ${pos ? "text-pos" : "text-neg"}`}>
            {pos ? "+" : ""}
            {quote.change_pct.toFixed(2)}%
          </span>
        ) : !active && quote && quote.open > 0 ? (
          <span className="flex items-center gap-1.5 font-mono text-2xs">
            <span className="text-ink-muted">O:{fmt(quote.open)}</span>
            <span className="text-pos">
              H:+{((quote.high - quote.open) / quote.open * 100).toFixed(2)}%
            </span>
            <span className="text-neg">
              L:{((quote.low - quote.open) / quote.open * 100).toFixed(2)}%
            </span>
          </span>
        ) : null}
      </div>

      {/* Delete × — visible on row hover */}
      <button
        onClick={(e) => { e.stopPropagation(); onRemove(); }}
        title="Remove from watchlist"
        className="absolute right-1.5 top-1.5 hidden rounded p-0.5 text-ink-muted hover:text-neg group-hover:block"
      >
        <svg width="10" height="10" viewBox="0 0 10 10" fill="currentColor">
          <path d="M1.41 0L0 1.41 3.59 5 0 8.59 1.41 10 5 6.41 8.59 10 10 8.59 6.41 5 10 1.41 8.59 0 5 3.59 1.41 0z" />
        </svg>
      </button>
    </div>
  );
}

// ── Main component ───��─────────────────────────────────────────────────────────

export function Watchlist() {
  const [tickers, setTickers] = useState<WatchItem[]>(loadTickers);
  const [exchange, setExchange] = useState<"NSE" | "BSE">("NSE");
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [dropOpen, setDropOpen] = useState(false);
  const [highlight, setHighlight] = useState(0);
  const searchRef = useRef<HTMLDivElement>(null);
  const active = isMarketActive();

  // Debounce search query
  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 220);
    return () => clearTimeout(t);
  }, [query]);

  // Close dropdown on outside click
  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (searchRef.current && !searchRef.current.contains(e.target as Node)) {
        setDropOpen(false);
      }
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  // ── Instrument search ─────────────────────────────────────────────────────
  const { data: searchData, isFetching: searching } = useQuery({
    queryKey: ["watchlist-search", exchange, debounced],
    queryFn: () =>
      apiGet<{ results: SearchResult[] }>(
        `/instruments/search?exchange=${exchange}&limit=10&q=${encodeURIComponent(debounced)}`
      ),
    enabled: dropOpen && debounced.length > 0,
    staleTime: 60_000,
  });
  const results = searchData?.results ?? [];

  // ── Live / OHLC quotes ───────���────────────────────────────────────────────
  const symbols = tickers.map((t) => t.label).join(",");
  const { data: quotesData } = useQuery({
    queryKey: ["watchlist-quotes", symbols],
    queryFn: () =>
      apiGet<Record<string, Quote>>(
        `/kite/quotes?instruments=${encodeURIComponent(symbols)}`
      ),
    enabled: tickers.length > 0,
    refetchInterval: active ? 15_000 : 60_000,
    staleTime: active ? 10_000 : 55_000,
  });
  const quotes = quotesData ?? {};

  // ── Mutations ─────────────────────────────────────────────────────────────
  function addTicker(r: SearchResult) {
    setTickers((prev) => {
      if (prev.some((t) => t.label === r.label)) return prev;
      const next = [...prev, r];
      saveTickers(next);
      return next;
    });
    setQuery("");
    setDropOpen(false);
  }

  function removeTicker(label: string) {
    setTickers((prev) => {
      const next = prev.filter((t) => t.label !== label);
      saveTickers(next);
      return next;
    });
  }

  // ── Keyboard nav ───���──────────────────────────────────────────────────────
  function onKeyDown(e: React.KeyboardEvent) {
    if (!dropOpen && (e.key === "ArrowDown" || e.key === "Enter")) {
      setDropOpen(true);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlight((h) => Math.min(h + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlight((h) => Math.max(h - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (results[highlight]) addTicker(results[highlight]);
    } else if (e.key === "Escape") {
      setDropOpen(false);
    }
  }

  // ── Render ────────────────────────────────────────────────────────────────
  return (
    <aside className="flex w-[260px] shrink-0 flex-col border-r border-line bg-surface">
      {/* Search bar */}
      <div className="relative border-b border-line p-2" ref={searchRef}>
        <div className="flex items-center gap-1.5">
          {/* Exchange toggle */}
          <select
            value={exchange}
            onChange={(e) => {
              setExchange(e.target.value as "NSE" | "BSE");
              setDropOpen(true);
            }}
            className="rounded border border-line bg-surface-alt px-1.5 py-1 text-2xs text-ink focus:outline-none focus:ring-1 focus:ring-brand"
          >
            <option value="NSE">NSE</option>
            <option value="BSE">BSE</option>
          </select>

          {/* Search input */}
          <div className="relative flex-1">
            <svg
              className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-ink-muted"
              width="12" height="12" viewBox="0 0 24 24"
              fill="none" stroke="currentColor" strokeWidth="2.5"
            >
              <circle cx="11" cy="11" r="7" />
              <path d="m21 21-4.3-4.3" />
            </svg>
            <input
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setDropOpen(true);
                setHighlight(0);
              }}
              onFocus={() => setDropOpen(true)}
              onKeyDown={onKeyDown}
              placeholder="Add symbol…"
              autoComplete="off"
              className="h-8 w-full rounded border border-line bg-surface-alt pl-6 pr-2 text-xs text-ink placeholder:text-ink-muted outline-none focus:border-brand"
            />
          </div>
        </div>

        {/* Search dropdown */}
        {dropOpen && (
          <div className="absolute left-2 right-2 top-full z-30 mt-0.5 max-h-52 overflow-y-auto rounded border border-line bg-surface shadow-lg">
            {searching && !results.length && (
              <div className="px-3 py-2 text-2xs text-ink-muted">Searching…</div>
            )}
            {!searching && debounced && !results.length && (
              <div className="px-3 py-2 text-2xs text-ink-muted">No results for "{debounced}"</div>
            )}
            {!debounced && !results.length && (
              <div className="px-3 py-2 text-2xs text-ink-muted">Type to search instruments…</div>
            )}
            {results.map((r, i) => (
              <button
                key={`${r.exchange}:${r.tradingsymbol}`}
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => addTicker(r)}
                onMouseEnter={() => setHighlight(i)}
                className={`flex w-full items-baseline justify-between gap-2 px-3 py-1.5 text-left ${
                  i === highlight ? "bg-brand-bg" : "hover:bg-surface-hover"
                }`}
              >
                <span className="font-mono text-xs font-medium text-ink">{r.tradingsymbol}</span>
                <span className="truncate text-2xs text-ink-muted">{r.name}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Section header */}
      <div className="flex items-center justify-between border-b border-line/40 px-3 py-1.5">
        <span className="text-2xs font-semibold uppercase tracking-wide text-ink-muted">
          Watchlist
        </span>
        <span className="text-2xs text-ink-muted">{tickers.length}</span>
      </div>

      {/* Ticker rows */}
      <div className="flex-1 overflow-y-auto">
        {tickers.length === 0 ? (
          <div className="px-3 py-6 text-center text-xs text-ink-muted">
            <div className="mb-1 text-lg">📋</div>
            Search above to add tickers
          </div>
        ) : (
          tickers.map((t) => (
            <WatchRow
              key={t.label}
              item={t}
              quote={quotes[t.label]}
              active={active}
              onRemove={() => removeTicker(t.label)}
            />
          ))
        )}
      </div>

      {/* Footer: market status */}
      <div className="border-t border-line px-3 py-1.5">
        <span className={`flex items-center gap-1.5 text-2xs ${active ? "text-pos" : "text-ink-muted"}`}>
          <span className={`h-1.5 w-1.5 rounded-full ${active ? "bg-pos animate-pulse" : "bg-ink-muted"}`} />
          {active ? "Market live — prices update every 15 s" : "Market closed · last session OHLC"}
        </span>
      </div>
    </aside>
  );
}
