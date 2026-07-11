import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPost } from "../../lib/api";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { MetricsGrid, type Metrics } from "../analytics/MetricsGrid";
import { InstrumentPicker, type Instrument } from "./InstrumentPicker";
import { DayDetailPanel } from "./DayDetailPanel";
import { useLeftRail } from "../../contexts/LeftRailContext";
import { ParamEditor, type ParamMap } from "../../components/ParamEditor";

// ── Types ─────────────────────────────────────────────────────────────────────

interface BacktestRow {
  id: number;
  strategy: string;
  strategy_full: string;
  symbol: string;
  timeframe: string;
  date_from: string;
  date_to: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  run_id?: number;
  metrics?: Metrics;
  error?: string;
  result?: { run_id?: number; metrics?: Metrics; error?: string };
}

interface Session {
  trade_id: number;
  session_date: string;
  direction: string;
  side: string;
  qty: number;
  entry_time: string;
  entry_price: number;
  exit_time: string | null;
  exit_price: number | null;
  pnl: number | null;
  exit_reason: string | null;
  status: string;
  opening_reference: number | null;
  armed: boolean;
  best_fav_pct: number | null;
  highest_milestone_pct: number | null;
  has_chart_data: boolean;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

const INPUT_CLS =
  "w-full rounded border border-line bg-surface-alt px-2.5 py-1.5 text-xs text-ink placeholder:text-ink-muted focus:outline-none focus:ring-1 focus:ring-brand";
const SELECT_CLS =
  "w-full rounded border border-line bg-surface-alt px-2.5 py-1.5 text-xs text-ink focus:outline-none focus:ring-1 focus:ring-brand";
const LABEL_CLS = "mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted";

function statusTone(s: string): "pos" | "neg" | "warn" | "muted" | "brand" {
  if (s === "done") return "pos";
  if (s === "error") return "neg";
  if (s === "running") return "brand";
  return "muted";
}

function fmtReason(r: string | null) {
  if (!r) return "—";
  if (r === "trailing_reversal") return "Trailing";
  if (r === "forced_squareoff") return "15:15";
  if (r === "strategy") return "Strategy";
  return r;
}

function fmt2(v: number) {
  return v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

// ── Backtest form ─────────────────────────────────────────────────────────────

function BacktestForm({ onSubmitted }: { onSubmitted: (id: number) => void }) {
  const qc = useQueryClient();
  const [strategy, setStrategy] = useState("");
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [timeframe, setTimeframe] = useState("5minute");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [capital, setCapital] = useState("100000");
  const [strategyParams, setStrategyParams] = useState<ParamMap>({});
  const [strategyDefaults, setStrategyDefaults] = useState<ParamMap>({});

  const { data: strats } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => apiGet<{ strategies: string[] }>("/engine/strategies"),
  });

  useEffect(() => {
    if (strats?.strategies.length && !strategy) {
      setStrategy(strats.strategies[0]);
    }
  }, [strats, strategy]);

  // Fetch profile whenever strategy changes to get default params
  const { data: profile, isFetching: profileLoading } = useQuery({
    queryKey: ["strategy-profile", strategy],
    queryFn: () =>
      apiGet<{ params: ParamMap }>(`/engine/strategies/${strategy}/profile`),
    enabled: !!strategy,
    staleTime: Infinity,   // strategy definitions don't change at runtime
  });

  const prevStrategyRef = useRef<string>("");

  useEffect(() => {
    if (!profile?.params) return;
    const { capital: c, ...rest } = profile.params;
    // Update sizing fields from profile defaults only when strategy actually changed
    if (strategy !== prevStrategyRef.current) {
      prevStrategyRef.current = strategy;
      if (c != null) setCapital(String(c));
      setStrategyDefaults(rest);
      setStrategyParams(rest);
    } else if (Object.keys(strategyDefaults).length === 0) {
      // First load — populate even if strategy key didn't change
      setStrategyDefaults(rest);
      setStrategyParams(rest);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profile, strategy]);

  const submit = useMutation({
    mutationFn: (body: object) => apiPost<{ id: number }>("/backtest", body),
    onSuccess: (data) => {
      qc.invalidateQueries({ queryKey: ["backtests"] });
      onSubmitted(data.id);
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!instrument) return;
    const params = {
      capital: parseFloat(capital) || 100000,
      ...strategyParams,
    };
    submit.mutate({
      strategy,
      symbol: String(instrument.instrument_token),
      timeframe,
      date_from: dateFrom,
      date_to: dateTo,
      params,
    });
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-3">
      <div>
        <label className={LABEL_CLS}>Strategy</label>
        <select value={strategy} onChange={(e) => setStrategy(e.target.value)} className={SELECT_CLS}>
          {strats?.strategies.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
      </div>

      <div>
        <label className={LABEL_CLS}>Instrument</label>
        <InstrumentPicker value={instrument} onChange={setInstrument} />
      </div>

      <div>
        <label className={LABEL_CLS}>Timeframe</label>
        <select value={timeframe} onChange={(e) => setTimeframe(e.target.value)} className={SELECT_CLS}>
          {["minute", "3minute", "5minute", "10minute", "15minute", "30minute", "60minute", "day"].map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <div>
          <label className={LABEL_CLS}>From</label>
          <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className={INPUT_CLS} required />
        </div>
        <div>
          <label className={LABEL_CLS}>To</label>
          <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className={INPUT_CLS} required />
        </div>
      </div>

      <div>
        <label className={LABEL_CLS}>Principal (₹)</label>
        <input
          type="number"
          min="1"
          step="any"
          value={capital}
          onChange={(e) => setCapital(e.target.value)}
          className={INPUT_CLS}
          placeholder="e.g. 100000"
          required
        />
        <p className="mt-0.5 text-2xs text-ink-muted">
          Qty = ⌊principal ÷ day-open price⌋
        </p>
      </div>

      <ParamEditor
        defaults={strategyDefaults}
        value={strategyParams}
        onChange={setStrategyParams}
        loading={profileLoading && Object.keys(strategyDefaults).length === 0}
      />

      {submit.error && (
        <p className="rounded border border-neg bg-neg-bg px-2 py-1.5 text-xs text-neg">
          {(submit.error as { message?: string }).message ?? "Submission failed"}
        </p>
      )}

      <Button type="submit" size="sm" disabled={submit.isPending || !strategy || !instrument}>
        {submit.isPending ? "Submitting…" : "Run Backtest"}
      </Button>
    </form>
  );
}

// ── Past backtests list ───────────────────────────────────────────────────────

function BacktestList({
  rows,
  selectedId,
  onSelect,
}: {
  rows: BacktestRow[];
  selectedId: number | null;
  onSelect: (id: number) => void;
}) {
  if (!rows.length) {
    return <p className="text-xs text-ink-muted">No backtests yet.</p>;
  }

  return (
    <div className="space-y-1.5">
      {rows.map((r) => (
        <button
          key={r.id}
          onClick={() => onSelect(r.id)}
          className={`w-full rounded border px-2.5 py-2 text-left transition-colors ${
            selectedId === r.id
              ? "border-brand bg-brand-bg"
              : "border-line hover:bg-surface-hover"
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink truncate">
              #{r.id} {r.strategy}
            </span>
            <Badge tone={statusTone(r.status)}>{r.status}</Badge>
          </div>
          <div className="mt-0.5 text-2xs text-ink-muted truncate">
            {r.symbol} · {r.timeframe}
          </div>
          <div className="text-2xs text-ink-muted">
            {r.date_from} → {r.date_to}
          </div>
          {r.metrics && (
            <div className="mt-0.5 text-2xs font-medium">
              <span className={r.metrics.total_pnl >= 0 ? "text-pos" : "text-neg"}>
                {r.metrics.total_pnl >= 0 ? "+" : ""}₹{r.metrics.total_pnl.toLocaleString("en-IN")}
              </span>
              <span className="ml-2 text-ink-muted">
                {r.metrics.total_trades}T · {r.metrics.win_rate ?? 0}%WR
              </span>
            </div>
          )}
          {r.error && (
            <div className="mt-0.5 text-2xs text-neg truncate">{r.error}</div>
          )}
        </button>
      ))}
    </div>
  );
}

// ── Sessions table ────────────────────────────────────────────────────────────

function SessionsTable({
  btId,
  sessions,
  selectedTradeId,
  onSelect,
}: {
  btId: number;
  sessions: Session[];
  selectedTradeId: number | null;
  onSelect: (id: number | null) => void;
}) {
  if (!sessions.length) {
    return <p className="text-xs text-ink-muted py-2">No trades recorded for this backtest.</p>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs border-collapse">
        <thead>
          <tr className="border-b border-line text-2xs uppercase tracking-wide text-ink-muted">
            <th className="py-1.5 pr-3 text-left font-medium">Date</th>
            <th className="py-1.5 pr-3 text-left font-medium">Dir</th>
            <th className="py-1.5 pr-3 text-right font-medium">Entry</th>
            <th className="py-1.5 pr-3 text-right font-medium">Exit</th>
            <th className="py-1.5 pr-3 text-right font-medium">P&L</th>
            <th className="py-1.5 pr-3 text-left font-medium">Reason</th>
            <th className="py-1.5 pr-3 text-center font-medium">Armed</th>
            <th className="py-1.5 text-right font-medium">Peak%</th>
          </tr>
        </thead>
        <tbody>
          {sessions.map((s) => {
            const isSelected = selectedTradeId === s.trade_id;
            const pnlPos = (s.pnl ?? 0) >= 0;
            return (
              <>
                <tr
                  key={s.trade_id}
                  onClick={() => onSelect(isSelected ? null : s.trade_id)}
                  className={`cursor-pointer border-b border-line transition-colors ${
                    isSelected
                      ? "bg-brand-bg"
                      : "hover:bg-surface-hover"
                  }`}
                >
                  <td className="py-1.5 pr-3 font-mono text-ink">
                    {s.session_date.slice(5).replace("-", "/")}
                    <span className="ml-1 text-ink-muted">{s.entry_time}</span>
                  </td>
                  <td className="py-1.5 pr-3">
                    <Badge tone={s.direction === "SHORT" ? "neg" : "pos"}>
                      {s.direction ?? s.side}
                    </Badge>
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono text-ink">
                    ₹{fmt2(s.entry_price)}
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono">
                    {s.exit_price != null ? (
                      <span className="text-ink">₹{fmt2(s.exit_price)}</span>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                    {s.exit_time && (
                      <span className="ml-1 text-2xs text-ink-muted">{s.exit_time}</span>
                    )}
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono font-medium">
                    {s.pnl != null ? (
                      <span className={pnlPos ? "text-pos" : "text-neg"}>
                        {pnlPos ? "+" : ""}₹{Math.abs(s.pnl).toLocaleString("en-IN")}
                      </span>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                  </td>
                  <td className="py-1.5 pr-3 text-ink-muted">
                    {fmtReason(s.exit_reason)}
                  </td>
                  <td className="py-1.5 pr-3 text-center">
                    {s.armed ? (
                      <span className="text-pos">●</span>
                    ) : (
                      <span className="text-ink-muted">○</span>
                    )}
                  </td>
                  <td className="py-1.5 text-right font-mono">
                    {s.best_fav_pct != null ? (
                      <span className="text-ink">{s.best_fav_pct.toFixed(2)}%</span>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                  </td>
                </tr>
                {isSelected && (
                  <tr key={`detail-${s.trade_id}`} className="bg-surface">
                    <td colSpan={8} className="px-0 pb-2">
                      <DayDetailPanel
                        btId={btId}
                        tradeId={s.trade_id}
                        sessionDate={s.session_date}
                        onClose={() => onSelect(null)}
                      />
                    </td>
                  </tr>
                )}
              </>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// ── Results panel ─────────────────────────────────────────────────────────────

function ResultsPanel({ btId }: { btId: number }) {
  const [selectedTradeId, setSelectedTradeId] = useState<number | null>(null);

  const { data: bt } = useQuery<BacktestRow>({
    queryKey: ["backtest", btId],
    queryFn: () => apiGet<BacktestRow>(`/backtest/${btId}`),
    refetchInterval: (q) =>
      q.state.data?.status === "running" || q.state.data?.status === "pending"
        ? 2000
        : false,
  });

  const { data: sessionsData } = useQuery<{ sessions: Session[] }>({
    queryKey: ["bt-sessions", btId],
    queryFn: () => apiGet<{ sessions: Session[] }>(`/backtest/${btId}/sessions`),
    enabled: bt?.status === "done",
  });

  // Reset selected trade when backtest changes
  useEffect(() => { setSelectedTradeId(null); }, [btId]);

  if (!bt) return <div className="text-xs text-ink-muted">Loading…</div>;

  if (bt.status === "pending" || bt.status === "running") {
    return (
      <div className="flex h-32 items-center justify-center gap-2 text-xs text-ink-muted">
        <span className="animate-spin">⟳</span>
        Backtest {bt.status}…
      </div>
    );
  }

  if (bt.status === "error") {
    return (
      <div className="rounded border border-neg bg-neg-bg px-4 py-3 text-xs text-neg">
        Backtest failed: {bt.result?.error ?? bt.error ?? "unknown error"}
      </div>
    );
  }

  const metrics: Metrics | undefined = bt?.result?.metrics ?? bt?.metrics;
  const sessions = sessionsData?.sessions ?? [];

  return (
    <div className="space-y-3">
      {/* Header */}
      <div className="text-xs text-ink-muted">
        #{bt.id} · {bt.strategy_full} · {bt.symbol} · {bt.timeframe} · {bt.date_from} → {bt.date_to}
      </div>

      {/* Metrics summary */}
      {metrics && <MetricsGrid m={metrics} />}

      {/* Sessions table */}
      <div>
        <div className="mb-1.5 flex items-center justify-between">
          <h3 className="text-2xs font-semibold uppercase tracking-wide text-ink-muted">
            Daily Sessions ({sessions.length})
          </h3>
          {selectedTradeId != null && (
            <button
              onClick={() => setSelectedTradeId(null)}
              className="text-2xs text-ink-muted hover:text-ink"
            >
              Clear selection
            </button>
          )}
        </div>
        {bt.status === "done" && !sessionsData ? (
          <p className="text-xs text-ink-muted">Loading sessions…</p>
        ) : (
          <SessionsTable
            btId={btId}
            sessions={sessions}
            selectedTradeId={selectedTradeId}
            onSelect={setSelectedTradeId}
          />
        )}
      </div>
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export function BacktestPage() {
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const qc = useQueryClient();
  const { setRailContent } = useLeftRail();

  const { data: backtests } = useQuery<BacktestRow[]>({
    queryKey: ["backtests"],
    queryFn: () => apiGet<BacktestRow[]>("/backtest"),
    refetchInterval: 5000,
  });

  // Inject the past-backtests list into the left rail while this page is mounted.
  // The cleanup resets the rail to the default <Watchlist /> on navigation away.
  useEffect(() => {
    setRailContent(
      <aside className="flex w-[260px] shrink-0 flex-col border-r border-line bg-surface">
        <div className="flex items-center justify-between border-b border-line px-3 py-2">
          <span className="text-2xs font-semibold uppercase tracking-wide text-ink-muted">
            Past Backtests
          </span>
          <span className="text-2xs text-ink-muted">{(backtests ?? []).length}</span>
        </div>
        <div className="flex-1 overflow-y-auto p-2">
          <BacktestList
            rows={backtests ?? []}
            selectedId={selectedId}
            onSelect={setSelectedId}
          />
        </div>
      </aside>
    );
    return () => setRailContent(null);
  }, [backtests, selectedId, setSelectedId, setRailContent]);

  function handleSubmitted(id: number) {
    setSelectedId(id);
    qc.invalidateQueries({ queryKey: ["backtests"] });
  }

  return (
    <div className="mx-auto max-w-7xl space-y-3">
      <h1 className="text-base font-semibold text-ink">Backtest Runner</h1>

      <div className="grid gap-3 lg:grid-cols-3">
        {/* Left: new backtest form only (past backtests moved to left rail) */}
        <div className="lg:col-span-1">
          <Card title="New backtest">
            <BacktestForm onSubmitted={handleSubmitted} />
          </Card>
        </div>

        {/* Right: sessions table + day detail */}
        <div className="lg:col-span-2">
          {selectedId ? (
            <Card title="Results">
              <ResultsPanel btId={selectedId} />
            </Card>
          ) : (
            <Card>
              <div className="flex h-48 items-center justify-center text-xs text-ink-muted">
                Select a backtest from the left panel to view daily sessions, or run a new one.
              </div>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
