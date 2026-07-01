import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPost } from "../../lib/api";
import { Button } from "../../components/ui/Button";

interface Props {
  open: boolean;
  onClose: () => void;
}

type Mode = "paper" | "live";

// ── Strategy profile (#8) ─────────────────────────────────────────────────────

interface StrategyProfile {
  instrument: string;
  timeframe: string;
  params: Record<string, unknown>;
  param_schema: Record<string, unknown>;
}

function StrategyPreview({ strategyName }: { strategyName: string }) {
  const { data, isLoading } = useQuery<StrategyProfile>({
    queryKey: ["strategy-profile", strategyName],
    queryFn: () =>
      apiGet<StrategyProfile>(
        `/engine/strategies/${encodeURIComponent(strategyName)}/profile`
      ),
    enabled: !!strategyName,
    staleTime: 30_000,
  });

  if (isLoading) return <div className="text-2xs text-ink-muted">Loading profile…</div>;
  if (!data) return null;

  return (
    <div className="rounded border border-line bg-surface-alt p-3 text-xs">
      <div className="mb-1.5 text-2xs font-semibold uppercase tracking-wide text-ink-muted">
        Strategy profile
      </div>
      <div className="space-y-1 text-ink-soft">
        <div>
          <span className="text-ink-muted">Instrument: </span>
          <span className="font-medium text-ink">{data.instrument || "—"}</span>
        </div>
        <div>
          <span className="text-ink-muted">Timeframe: </span>
          <span className="font-medium text-ink">{data.timeframe || "—"}</span>
        </div>
        {Object.keys(data.params).length > 0 && (
          <div>
            <span className="text-ink-muted">Default params: </span>
            <span className="font-mono text-ink">{JSON.stringify(data.params)}</span>
          </div>
        )}
      </div>
    </div>
  );
}

// ── Preflight checklist (#2) ──────────────────────────────────────────────────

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
        {check.detail && (
          <span className="ml-2 text-2xs text-ink-muted">{check.detail}</span>
        )}
      </div>
    </div>
  );
}

function PreflightPanel({
  strategy,
  mode,
  onProceed,
  onBack,
}: {
  strategy: string;
  mode: Mode;
  onProceed: () => void;
  onBack: () => void;
}) {
  const { data, isLoading, error } = useQuery<PreflightResult>({
    queryKey: ["preflight", mode, strategy],
    queryFn: () =>
      apiGet<PreflightResult>(
        `/engine/preflight?mode=${mode}&strategy=${encodeURIComponent(strategy)}`
      ),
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

      {isLoading && (
        <div className="flex items-center gap-2 text-xs text-ink-muted">
          <span className="animate-spin">↻</span> Running checks…
        </div>
      )}

      {error && (
        <div className="text-xs text-neg">Failed to load preflight checks.</div>
      )}

      {data && (
        <div className="space-y-2">
          {data.checks.map((c) => (
            <CheckRow key={c.id} check={c} />
          ))}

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
        <Button type="button" variant="ghost" size="sm" onClick={onBack}>
          ← Back
        </Button>
        <Button
          type="button"
          size="sm"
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

// ── Start modal ───────────────────────────────────────────────────────────────

export function StartModal({ open, onClose }: Props) {
  const qc = useQueryClient();
  const overlayRef = useRef<HTMLDivElement>(null);
  const [strategy, setStrategy] = useState("");
  const [mode, setMode] = useState<Mode>("paper");
  const [paramsRaw, setParamsRaw] = useState("{}");
  const [paramsErr, setParamsErr] = useState("");
  const [showPreflight, setShowPreflight] = useState(false);

  const { data: strats } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => apiGet<{ strategies: string[] }>("/engine/strategies"),
    enabled: open,
  });

  useEffect(() => {
    if (strats?.strategies.length && !strategy) {
      setStrategy(strats.strategies[0]);
    }
  }, [strats, strategy]);

  // Reset preflight view when modal opens/closes or params change
  useEffect(() => {
    if (!open) setShowPreflight(false);
  }, [open]);

  const start = useMutation({
    mutationFn: (vars: { strategy: string; mode: Mode; params: Record<string, unknown> }) =>
      apiPost("/engine/start", vars),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["engine-status"] });
      onClose();
    },
  });

  function handleConfigSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      JSON.parse(paramsRaw);
      setParamsErr("");
    } catch {
      setParamsErr("Params must be valid JSON");
      return;
    }
    // For live mode: show preflight first; for paper: show preflight too (always good UX)
    setShowPreflight(true);
  }

  function handleProceed() {
    let params: Record<string, unknown> = {};
    try { params = JSON.parse(paramsRaw); } catch { /* already validated */ }
    start.mutate({ strategy, mode, params });
  }

  if (!open) return null;

  return (
    <div
      ref={overlayRef}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
      onClick={(e) => { if (e.target === overlayRef.current) onClose(); }}
    >
      <div className="w-full max-w-md rounded border border-line bg-surface shadow-xl">
        <header className="flex items-center justify-between border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">
            {showPreflight ? "Pre-flight check" : "Start Engine"}
          </h2>
          <button
            onClick={onClose}
            className="rounded p-1 text-ink-muted hover:bg-surface-hover"
            aria-label="Close"
          >
            ✕
          </button>
        </header>

        {/* Preflight step */}
        {showPreflight ? (
          <PreflightPanel
            strategy={strategy}
            mode={mode}
            onProceed={handleProceed}
            onBack={() => setShowPreflight(false)}
          />
        ) : (
          /* Config step */
          <form onSubmit={handleConfigSubmit} className="space-y-4 p-4">
            {/* Strategy */}
            <div>
              <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">
                Strategy
              </label>
              {strats?.strategies.length ? (
                <select
                  value={strategy}
                  onChange={(e) => setStrategy(e.target.value)}
                  className="w-full rounded border border-line bg-surface-alt px-2.5 py-1.5 text-sm text-ink focus:outline-none focus:ring-1 focus:ring-brand"
                >
                  {strats.strategies.map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
              ) : (
                <div className="text-xs text-ink-muted">No strategies found in strategies/</div>
              )}
              {/* Strategy preview panel (#8) */}
              {strategy && (
                <div className="mt-2">
                  <StrategyPreview strategyName={strategy} />
                </div>
              )}
            </div>

            {/* Mode */}
            <div>
              <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">
                Mode
              </label>
              <div className="flex gap-2">
                {(["paper", "live"] as Mode[]).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setMode(m)}
                    className={`flex-1 rounded border py-1.5 text-xs font-medium transition-colors ${
                      mode === m
                        ? m === "live"
                          ? "border-sell bg-neg-bg text-neg"
                          : "border-brand bg-brand-bg text-brand"
                        : "border-line text-ink-muted hover:bg-surface-hover"
                    }`}
                  >
                    {m === "live" ? "⚡ Live" : "◎ Paper"}
                  </button>
                ))}
              </div>
              {mode === "live" && (
                <p className="mt-1 text-2xs text-neg">
                  Live mode places real orders. A pre-flight checklist will show next.
                </p>
              )}
            </div>

            {/* Param overrides */}
            <div>
              <label className="mb-1 block text-2xs font-medium uppercase tracking-wide text-ink-muted">
                Param overrides (JSON)
              </label>
              <textarea
                value={paramsRaw}
                onChange={(e) => setParamsRaw(e.target.value)}
                rows={3}
                className={`w-full rounded border px-2.5 py-1.5 font-mono text-xs text-ink focus:outline-none focus:ring-1 focus:ring-brand ${
                  paramsErr ? "border-neg bg-neg-bg" : "border-line bg-surface-alt"
                }`}
                placeholder='{"qty": 5}'
              />
              {paramsErr && <p className="mt-1 text-2xs text-neg">{paramsErr}</p>}
            </div>

            {start.error && (
              <p className="rounded border border-neg-bg bg-neg-bg px-3 py-2 text-xs text-neg">
                {(start.error as { message?: string })?.message ?? "Failed to start engine"}
              </p>
            )}

            <div className="flex justify-end gap-2 pt-1">
              <Button type="button" variant="ghost" size="sm" onClick={onClose}>
                Cancel
              </Button>
              <Button
                type="submit"
                size="sm"
                variant={mode === "live" ? "danger" : "primary"}
                disabled={!strategy}
              >
                {mode === "live" ? "Next — Pre-flight →" : "Next →"}
              </Button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
