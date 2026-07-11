import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../../lib/api";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { InstrumentPicker, type Instrument } from "../backtest/InstrumentPicker";

interface OhlcDay {
  date: string;
  label: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

interface FetchQuery {
  instrument: string;
  dateFrom: string;
  dateTo: string;
}

function fmt(v: number): string {
  return v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function fmtVol(v: number): string {
  if (v >= 1e7) return `${(v / 1e7).toFixed(2)}Cr`;
  if (v >= 1e5) return `${(v / 1e5).toFixed(2)}L`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(0)}K`;
  return String(v);
}

const INPUT_CLS =
  "rounded border border-line bg-surface-alt px-2.5 py-1.5 text-xs text-ink focus:outline-none focus:ring-1 focus:ring-brand";

export function OhlcView() {
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [dateFrom, setDateFrom] = useState(() => {
    const d = new Date();
    d.setMonth(d.getMonth() - 1);
    return d.toISOString().slice(0, 10);
  });
  const [dateTo, setDateTo] = useState(() => new Date().toISOString().slice(0, 10));
  const [fetchQuery, setFetchQuery] = useState<FetchQuery | null>(null);

  const { data: ohlcData, isLoading, error } = useQuery<OhlcDay[]>({
    queryKey: ["analytics-ohlc", fetchQuery],
    queryFn: () => {
      if (!fetchQuery) return Promise.resolve([]);
      const qs = [
        `instrument=${encodeURIComponent(fetchQuery.instrument)}`,
        `date_from=${fetchQuery.dateFrom}`,
        `date_to=${fetchQuery.dateTo}`,
      ].join("&");
      return apiGet<OhlcDay[]>(`/analytics/ohlc?${qs}`);
    },
    enabled: fetchQuery !== null,
    staleTime: 5 * 60 * 1000,
  });

  function handleFetch(e: React.FormEvent) {
    e.preventDefault();
    if (!instrument) return;
    setFetchQuery({ instrument: instrument.label, dateFrom, dateTo });
  }

  const rows = ohlcData ?? [];
  const lastClose = rows.length ? rows[rows.length - 1].close : null;
  const firstClose = rows.length ? rows[0].close : null;
  const periodChange =
    lastClose !== null && firstClose !== null
      ? ((lastClose - firstClose) / firstClose) * 100
      : null;
  const periodHigh = rows.length ? Math.max(...rows.map((r) => r.high)) : null;
  const periodLow  = rows.length ? Math.min(...rows.map((r) => r.low))  : null;

  return (
    <div className="space-y-3">
      {/* ── Filters ───────────────────────────────────────────────────────────── */}
      <Card>
        <form onSubmit={handleFetch} className="space-y-3">
          <div>
            <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">
              Instrument
            </label>
            <InstrumentPicker value={instrument} onChange={setInstrument} />
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">
                From
              </label>
              <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className={INPUT_CLS} />
            </div>
            <div>
              <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">
                To
              </label>
              <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className={INPUT_CLS} />
            </div>
            <Button type="submit" size="sm" disabled={!instrument || isLoading}>
              {isLoading ? "Loading…" : "Fetch"}
            </Button>
          </div>
        </form>
      </Card>

      {/* ── Error ─────────────────────────────────────────────────────────────── */}
      {error && (
        <div className="rounded border border-neg/30 bg-neg-bg px-3 py-2 text-xs text-neg">
          {(error as { message?: string }).message ?? "Failed to fetch OHLC data. Make sure Kite is connected."}
        </div>
      )}

      {/* ── Summary strip ─────────────────────────────────────────────────────── */}
      {rows.length > 0 && periodChange !== null && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {[
            { label: "Last close",    value: lastClose  != null ? `₹${fmt(lastClose)}`  : "—", tone: periodChange >= 0 ? "text-pos" : "text-neg" },
            { label: "Period change", value: periodChange >= 0 ? `+${periodChange.toFixed(2)}%` : `${periodChange.toFixed(2)}%`, tone: periodChange >= 0 ? "text-pos" : "text-neg" },
            { label: "Period high",   value: periodHigh != null ? `₹${fmt(periodHigh)}` : "—", tone: "text-pos" },
            { label: "Period low",    value: periodLow  != null ? `₹${fmt(periodLow)}`  : "—", tone: "text-neg" },
          ].map(({ label, value, tone }) => (
            <div key={label} className="rounded border border-line bg-surface p-3">
              <div className="text-2xs uppercase tracking-wide text-ink-muted">{label}</div>
              <div className={`num mt-1 text-sm font-semibold ${tone}`}>{value}</div>
            </div>
          ))}
        </div>
      )}

      {/* ── OHLC table ────────────────────────────────────────────────────────── */}
      {rows.length > 0 && (
        <Card title={`${fetchQuery?.instrument} — ${rows.length} sessions`}>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-line text-2xs uppercase tracking-wide text-ink-muted">
                  <th className="py-2 pr-4 text-left font-medium">Date</th>
                  <th className="py-2 pr-4 text-right font-medium">Open</th>
                  <th className="py-2 pr-4 text-right font-medium">High</th>
                  <th className="py-2 pr-4 text-right font-medium">Low</th>
                  <th className="py-2 pr-4 text-right font-medium">Close</th>
                  <th className="py-2 pr-4 text-right font-medium">Chg %</th>
                  <th className="py-2 text-right font-medium">Volume</th>
                </tr>
              </thead>
              <tbody>
                {[...rows].reverse().map((d) => {
                  const isUp = d.close >= d.open;
                  const chg     = ((d.close - d.open) / d.open) * 100;
                  const highPct = ((d.high  - d.open) / d.open) * 100;
                  const lowPct  = ((d.low   - d.open) / d.open) * 100;
                  return (
                    <tr key={d.date} className="border-b border-line/50 last:border-0 hover:bg-surface-hover">
                      <td className="py-1.5 pr-4 font-medium text-ink">{d.label}</td>
                      <td className="py-1.5 pr-4 text-right font-mono text-ink-muted">{fmt(d.open)}</td>
                      <td className="py-1.5 pr-4 text-right font-mono text-pos">
                        {fmt(d.high)}
                        <span className="ml-1.5 text-2xs opacity-70">+{highPct.toFixed(2)}%</span>
                      </td>
                      <td className="py-1.5 pr-4 text-right font-mono text-neg">
                        {fmt(d.low)}
                        <span className="ml-1.5 text-2xs opacity-70">{lowPct.toFixed(2)}%</span>
                      </td>
                      <td className={`py-1.5 pr-4 text-right font-mono font-semibold ${isUp ? "text-pos" : "text-neg"}`}>
                        {fmt(d.close)}
                      </td>
                      <td className={`py-1.5 pr-4 text-right font-mono ${isUp ? "text-pos" : "text-neg"}`}>
                        {isUp ? "+" : ""}{chg.toFixed(2)}%
                      </td>
                      <td className="py-1.5 text-right font-mono text-ink-muted">{fmtVol(d.volume)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* ── Empty / prompt states ─────────────────────────────────────────────── */}
      {!isLoading && rows.length === 0 && fetchQuery && (
        <Card>
          <div className="flex h-20 items-center justify-center text-xs text-ink-muted">
            No OHLC data returned for the selected range.
          </div>
        </Card>
      )}
      {!fetchQuery && (
        <Card>
          <div className="flex h-24 items-center justify-center text-xs text-ink-muted">
            Select an instrument and date range, then click Fetch.
          </div>
        </Card>
      )}
    </div>
  );
}
