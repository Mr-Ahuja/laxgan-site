import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPost } from "../../lib/api";
import { Button } from "../../components/ui/Button";
import { ParamEditor, type ParamMap } from "../../components/ParamEditor";
import { InstrumentPicker, type Instrument } from "../backtest/InstrumentPicker";

interface Props {
  open: boolean;
  onClose: () => void;
}

type Mode = "paper" | "live";
type LaunchMode = "now" | "schedule";
type ExecutionMode = "tick" | "candle";

interface StrategyProfile {
  instrument: string;
  timeframe: string;
  params: Record<string, unknown>;
  param_schema: Record<string, unknown>;
}

// ── Preflight checklist ───────────────────────────────────────────────────────

interface PreflightCheck {
  id: string;
  label: string;
  pass: boolean;
  detail?: string | null;
  required: boolean;
}

interface PreflightResult {
  checks: PreflightCheck[];
  ready: boolean;
  mode: string;
}

function CheckRow({ check }: { check: PreflightCheck }) {
  const icon = check.pass ? "✓" : check.required ? "✗" : "⚠";
  const iconCls = check.pass ? "text-pos" : check.required ? "text-neg" : "text-warn";
  const labelCls = check.pass ? "text-ink" : check.required ? "text-neg font-medium" : "text-ink-soft";
  return (
    <div className="flex items-baseline gap-2">
      <span className={`w-3 shrink-0 text-center text-xs ${iconCls}`}>{icon}</span>
      <div className="flex-1">
        <span className={`text-xs ${labelCls}`}>{check.label}</span>
        {check.detail && <span className="ml-2 text-2xs text-ink-muted">{check.detail}</span>}
      </div>
    </div>
  );
}

function PreflightPanel({
  strategy, mode, onProceed, onBack,
}: {
  strategy: string; mode: Mode; onProceed: () => void; onBack: () => void;
}) {
  const { data, isLoading, error } = useQuery<PreflightResult>({
    queryKey: ["preflight", mode, strategy],
    queryFn: () => apiGet<PreflightResult>(`/engine/preflight?mode=${mode}&strategy=${encodeURIComponent(strategy)}`),
    staleTime: 5_000,
  });

  return (
    <div className="space-y-4 p-4">
      <div>
        <div className="mb-1 text-sm font-semibold text-ink">
          {mode === "live" ? "⚡ Live Start — Readiness check" : "Paper Start — Readiness check"}
        </div>
        <p className="text-2xs text-ink-muted">
          {mode === "live"
            ? "Live mode places real orders with Zerodha Kite. All required checks must pass."
            : "Paper mode simulates fills. Review the configuration before starting."}
        </p>
      </div>
      {isLoading && <div className="flex items-center gap-2 text-xs text-ink-muted"><span className="animate-spin">↻</span> Running checks…</div>}
      {error && <div className="text-xs text-neg">Failed to load preflight checks.</div>}
      {data && (
        <div className="space-y-2">
          {data.checks.map((c) => <CheckRow key={c.id} check={c} />)}
          {!data.ready && (
            <div className="rounded border border-neg/30 bg-neg-bg px-3 py-2 text-xs text-neg">
              {mode === "live"
                ? "One or more required checks failed. Fix them before starting live."
                : "Some checks failed but you can still start in paper mode."}
            </div>
          )}
        </div>
      )}
      <div className="flex justify-between gap-2 border-t border-line pt-3">
        <Button type="button" variant="ghost" size="sm" onClick={onBack}>← Back</Button>
        <Button
          type="button" size="sm"
          variant={mode === "live" ? "danger" : "primary"}
          disabled={isLoading || (mode === "live" && data != null && !data.ready)}
          onClick={onProceed}
        >
          {mode === "live" ? "Confirm — Start Live" : "Start Paper"}
        </Button>
      </div>
    </div>
  );
}

// ── Shared config fields ──────────────────────────────────────────────────────

function ConfigFields({
  strats, strategy, onStrategyChange,
  profile, profileLoading,
  instrument, onInstrumentChange,
  mode, onModeChange,
  executionMode, onExecutionModeChange,
  capital, onCapitalChange,
  strategyDefaults, strategyParams, onParamsChange,
}: {
  strats: string[];
  strategy: string; onStrategyChange: (s: string) => void;
  profile: StrategyProfile | undefined; profileLoading: boolean;
  instrument: Instrument | null; onInstrumentChange: (i: Instrument | null) => void;
  mode: Mode; onModeChange: (m: Mode) => void;
  executionMode: ExecutionMode; onExecutionModeChange: (m: ExecutionMode) => void;
  capital: string; onCapitalChange: (c: string) => void;
  strategyDefaults: ParamMap; strategyParams: ParamMap;
  onParamsChange: (p: ParamMap) => void;
}) {
  const hasCapital = profile?.params && "capital" in profile.params;
  return (
    <>
      {/* Strategy */}
      <div>
        <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">Strategy</label>
        {strats.length ? (
          <select value={strategy} onChange={(e) => onStrategyChange(e.target.value)}
            className="w-full rounded border border-line bg-surface-alt px-2.5 py-1.5 text-sm text-ink focus:outline-none focus:ring-1 focus:ring-brand">
            {strats.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        ) : (
          <div className="text-xs text-ink-muted">No strategies found</div>
        )}
        {profile?.timeframe && !profileLoading && executionMode === "candle" && (
          <div className="mt-1.5">
            <span className="rounded bg-surface-alt px-1.5 py-0.5 font-mono text-2xs text-ink-muted">
              candle: {profile.timeframe}
            </span>
          </div>
        )}
      </div>

      {/* Instrument */}
      <div>
        <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">Instrument</label>
        <InstrumentPicker value={instrument} onChange={onInstrumentChange} />
        {!instrument && profile?.instrument && (
          <p className="mt-0.5 text-2xs text-ink-muted">
            Defaults to strategy setting: <span className="font-mono">{profile.instrument}</span>
          </p>
        )}
      </div>

      {/* Mode */}
      <div>
        <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">Mode</label>
        <div className="flex gap-2">
          {(["paper", "live"] as Mode[]).map((m) => (
            <button key={m} type="button" onClick={() => onModeChange(m)}
              className={`flex-1 rounded border py-1.5 text-xs font-medium transition-colors ${
                mode === m
                  ? m === "live" ? "border-sell bg-neg-bg text-neg" : "border-brand bg-brand-bg text-brand"
                  : "border-line text-ink-muted hover:bg-surface-hover"
              }`}>
              {m === "live" ? "⚡ Live" : "◎ Paper"}
            </button>
          ))}
        </div>
        {mode === "live" && (
          <p className="mt-1 text-2xs text-neg">Live mode places real orders.</p>
        )}
      </div>

      {/* Execution mode */}
      <div>
        <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">Execution</label>
        <div className="flex gap-2">
          {(["tick", "candle"] as ExecutionMode[]).map((em) => (
            <button key={em} type="button" onClick={() => onExecutionModeChange(em)}
              className={`flex-1 rounded border py-1.5 text-xs font-medium transition-colors ${
                executionMode === em
                  ? "border-brand bg-brand-bg text-brand"
                  : "border-line text-ink-muted hover:bg-surface-hover"
              }`}>
              {em === "tick" ? "Every tick" : "Candle close"}
            </button>
          ))}
        </div>
        <p className="mt-0.5 text-2xs text-ink-muted">
          {executionMode === "tick"
            ? "Reacts to every price update. Intraday cash equity — no F&O."
            : "Reacts when a candle bar closes. For indicator-driven strategies."}
        </p>
      </div>

      {/* Principal */}
      {hasCapital && (
        <div>
          <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">Principal (₹)</label>
          <input
            type="number" min="1" step="any" value={capital}
            onChange={(e) => onCapitalChange(e.target.value)}
            className="w-full rounded border border-line bg-surface-alt px-2.5 py-1.5 text-xs text-ink focus:outline-none focus:ring-1 focus:ring-brand"
            placeholder="e.g. 100000" required
          />
          <p className="mt-0.5 text-2xs text-ink-muted">Qty = ⌊principal ÷ day-open price⌋</p>
        </div>
      )}

      {/* Strategy params */}
      <ParamEditor
        defaults={strategyDefaults}
        value={strategyParams}
        onChange={onParamsChange}
        loading={profileLoading && Object.keys(strategyDefaults).length === 0}
      />
    </>
  );
}

// ── Main modal ────────────────────────────────────────────────────────────────

export function StartModal({ open, onClose }: Props) {
  const qc = useQueryClient();
  const overlayRef = useRef<HTMLDivElement>(null);

  // Tab state
  const [launchMode, setLaunchMode] = useState<LaunchMode>("now");
  const [scheduleDate, setScheduleDate] = useState(() => {
    const d = new Date(); d.setDate(d.getDate() + 1);
    return d.toISOString().slice(0, 10);
  });

  // Config state
  const [strategy, setStrategy] = useState("");
  const [mode, setMode] = useState<Mode>("paper");
  const [executionMode, setExecutionMode] = useState<ExecutionMode>("tick");
  const [showPreflight, setShowPreflight] = useState(false);
  const [capital, setCapital] = useState("100000");
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [strategyDefaults, setStrategyDefaults] = useState<ParamMap>({});
  const [strategyParams, setStrategyParams] = useState<ParamMap>({});
  const prevStrategyRef = useRef<string>("");

  const { data: strats } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => apiGet<{ strategies: string[] }>("/engine/strategies"),
    enabled: open,
  });

  useEffect(() => {
    if (strats?.strategies.length && !strategy) setStrategy(strats.strategies[0]);
  }, [strats, strategy]);

  const { data: profile, isFetching: profileLoading } = useQuery<StrategyProfile>({
    queryKey: ["strategy-profile", strategy],
    queryFn: () => apiGet<StrategyProfile>(`/engine/strategies/${encodeURIComponent(strategy)}/profile`),
    enabled: !!strategy,
    staleTime: Infinity,
  });

  useEffect(() => {
    if (!profile?.params) return;
    const { capital: c, ...rest } = profile.params;
    if (strategy !== prevStrategyRef.current) {
      prevStrategyRef.current = strategy;
      if (c != null) setCapital(String(c));
      setStrategyDefaults(rest);
      setStrategyParams(rest);
      setInstrument(null);
    } else if (Object.keys(strategyDefaults).length === 0) {
      setStrategyDefaults(rest);
      setStrategyParams(rest);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profile, strategy]);

  useEffect(() => {
    if (!open) { setShowPreflight(false); }
  }, [open]);

  // Start-now mutation
  const start = useMutation({
    mutationFn: (vars: { strategy: string; mode: Mode; params: Record<string, unknown>; instrument?: string; execution_mode: ExecutionMode }) =>
      apiPost("/engine/start", vars),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["engine-status"] });
      onClose();
    },
  });

  // Schedule mutation
  const schedule = useMutation({
    mutationFn: (vars: { strategy: string; instrument?: string; mode: Mode; params: Record<string, unknown>; scheduled_date: string; execution_mode: ExecutionMode }) =>
      apiPost("/engine/schedule", vars),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedules"] });
    },
  });

  const hasCapital = profile?.params && "capital" in profile.params;

  function buildParams(): Record<string, unknown> {
    return {
      ...(hasCapital ? { capital: parseFloat(capital) || 100000 } : {}),
      ...strategyParams,
    };
  }

  function handleConfigSubmit(e: React.FormEvent) {
    e.preventDefault();
    const instrumentLabel = instrument?.label ?? profile?.instrument ?? undefined;
    if (launchMode === "schedule") {
      schedule.mutate({ strategy, instrument: instrumentLabel, mode, params: buildParams(), scheduled_date: scheduleDate, execution_mode: executionMode });
    } else {
      setShowPreflight(true);
    }
  }

  function handleProceed() {
    const instrumentLabel = instrument?.label ?? profile?.instrument ?? undefined;
    start.mutate({ strategy, mode, params: buildParams(), instrument: instrumentLabel, execution_mode: executionMode });
  }

  if (!open) return null;

  // Schedule success confirmation
  if (launchMode === "schedule" && schedule.isSuccess) {
    return (
      <div ref={overlayRef} className="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
        onClick={(e) => { if (e.target === overlayRef.current) onClose(); }}>
        <div className="w-full max-w-md rounded border border-line bg-surface shadow-xl">
          <header className="flex items-center justify-between border-b border-line px-4 py-3">
            <h2 className="text-sm font-semibold text-ink">Scheduled</h2>
            <button onClick={onClose} className="rounded p-1 text-ink-muted hover:bg-surface-hover" aria-label="Close">✕</button>
          </header>
          <div className="space-y-3 p-4 text-center">
            <div className="text-2xl">📅</div>
            <div className="text-sm font-semibold text-ink">
              Scheduled for {scheduleDate}
            </div>
            <p className="text-xs text-ink-muted">
              The engine will auto-start at 09:15 IST on{" "}
              <span className="font-mono font-medium text-ink">{scheduleDate}</span> in{" "}
              <span className={mode === "live" ? "text-neg font-medium" : "text-brand font-medium"}>
                {mode} mode
              </span>.
            </p>
            <p className="text-xs text-ink-muted">
              You can delete this schedule from the Scheduled Runs panel on the dashboard.
            </p>
            <Button size="sm" onClick={onClose}>Done</Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div ref={overlayRef} className="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
      onClick={(e) => { if (e.target === overlayRef.current) onClose(); }}>
      <div className="w-full max-w-md rounded border border-line bg-surface shadow-xl">
        <header className="flex items-center justify-between border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">
            {showPreflight ? "Pre-flight check" : "Start Engine"}
          </h2>
          <button onClick={onClose} className="rounded p-1 text-ink-muted hover:bg-surface-hover" aria-label="Close">✕</button>
        </header>

        {showPreflight ? (
          <PreflightPanel strategy={strategy} mode={mode} onProceed={handleProceed} onBack={() => setShowPreflight(false)} />
        ) : (
          <form onSubmit={handleConfigSubmit}>
            {/* Launch mode tabs */}
            <div className="flex border-b border-line">
              {(["now", "schedule"] as LaunchMode[]).map((lm) => (
                <button
                  key={lm}
                  type="button"
                  onClick={() => { setLaunchMode(lm); schedule.reset(); }}
                  className={`flex-1 py-2 text-xs font-medium transition-colors ${
                    launchMode === lm
                      ? "border-b-2 border-brand text-brand"
                      : "text-ink-muted hover:text-ink"
                  }`}
                >
                  {lm === "now" ? "▶ Start Now" : "📅 Schedule"}
                </button>
              ))}
            </div>

            <div className="space-y-4 p-4">
              {/* Date picker — only in schedule mode */}
              {launchMode === "schedule" && (
                <div>
                  <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">
                    Trading date
                  </label>
                  <input
                    type="date"
                    value={scheduleDate}
                    min={new Date().toISOString().slice(0, 10)}
                    onChange={(e) => setScheduleDate(e.target.value)}
                    className="w-full rounded border border-line bg-surface-alt px-2.5 py-1.5 text-xs text-ink focus:outline-none focus:ring-1 focus:ring-brand"
                    required
                  />
                  <p className="mt-0.5 text-2xs text-ink-muted">
                    Engine will auto-start at 09:15 IST on this date.
                  </p>
                </div>
              )}

              <ConfigFields
                strats={strats?.strategies ?? []}
                strategy={strategy} onStrategyChange={setStrategy}
                profile={profile} profileLoading={profileLoading}
                instrument={instrument} onInstrumentChange={setInstrument}
                mode={mode} onModeChange={setMode}
                executionMode={executionMode} onExecutionModeChange={setExecutionMode}
                capital={capital} onCapitalChange={setCapital}
                strategyDefaults={strategyDefaults}
                strategyParams={strategyParams}
                onParamsChange={setStrategyParams}
              />

              {(start.error || schedule.error) && (
                <p className="rounded border border-neg-bg bg-neg-bg px-3 py-2 text-xs text-neg">
                  {((start.error || schedule.error) as { message?: string })?.message ?? "Failed"}
                </p>
              )}

              <div className="flex justify-end gap-2 pt-1">
                <Button type="button" variant="ghost" size="sm" onClick={onClose}>Cancel</Button>
                {launchMode === "now" ? (
                  <Button type="submit" size="sm" variant={mode === "live" ? "danger" : "primary"} disabled={!strategy}>
                    {mode === "live" ? "Next — Pre-flight →" : "Next →"}
                  </Button>
                ) : (
                  <Button type="submit" size="sm" variant={mode === "live" ? "danger" : "primary"}
                    disabled={!strategy || !scheduleDate || schedule.isPending}>
                    {schedule.isPending ? "Scheduling…" : `Schedule for ${scheduleDate}`}
                  </Button>
                )}
              </div>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
