import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPost } from "../../lib/api";
import { StatTile } from "../../components/ui/StatTile";
import { Card } from "../../components/ui/Card";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { useEngineStore, type EnginePhase, type EngineStatus } from "../../stores/engineStore";
import { StartModal } from "./StartModal";
import { PositionCard } from "./PositionCard";
import { ActivityFeed } from "./ActivityFeed";
import { ScheduledRunsPanel } from "./ScheduledRunsPanel";

// ── Phase display config (#1) ─────────────────────────────────────────────────

const PHASE_META: Record<
  EnginePhase,
  { label: string; tone: "muted" | "brand" | "neg" | "warn"; dot?: boolean; description?: string }
> = {
  idle:              { label: "Idle",            tone: "muted",  dot: true,  description: "Connect Kite to begin" },
  kite_connected:    { label: "Kite connected",  tone: "brand",  dot: true,  description: "Ready to start" },
  running_paper:     { label: "Paper",           tone: "brand",  dot: true,  description: "Simulated fills, live market data" },
  running_live:      { label: "Live",            tone: "neg",    dot: true,  description: "Real orders · monitor closely" },
  running_backtest:  { label: "Backtest",        tone: "brand",  dot: false, description: "Historical replay" },
  safe_mode:         { label: "SAFE MODE",       tone: "neg",    dot: false, description: "Position mismatch — operator action required" },
  halted:            { label: "Halted",          tone: "neg",    dot: false, description: "Daily loss limit reached" },
  error:             { label: "Error",           tone: "neg",    dot: false, description: "Unexpected engine error" },
};

// ── Kill switch dialog ────────────────────────────────────────────────────────

function KillDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [token, setToken] = useState("");
  const overlayRef = useRef<HTMLDivElement>(null);

  const kill = useMutation({
    mutationFn: () =>
      fetch("/api/engine/kill", {
        method: "POST",
        headers: {
          "X-Kill-Token": token,
          "X-CSRF-Token": document.cookie.match(/csrf=([^;]*)/)?.[1] ?? "",
        },
        credentials: "include",
      }).then(async (r) => {
        if (!r.ok) throw new Error((await r.json()).detail ?? "Kill failed");
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["engine-status"] });
      onClose();
    },
  });

  return (
    <div
      ref={overlayRef}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60"
      onClick={(e) => { if (e.target === overlayRef.current) onClose(); }}
    >
      <div className="w-full max-w-sm rounded border border-neg bg-surface shadow-xl">
        <div className="border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-neg">Kill Switch</h2>
        </div>
        <div className="space-y-3 p-4">
          <p className="text-xs text-ink-soft">
            Immediately squares off any open position and halts the engine permanently for
            this session. Enter the kill token to confirm.
          </p>
          <input
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="Kill token"
            autoFocus
            className="w-full rounded border border-line bg-surface-alt px-2.5 py-1.5 text-sm text-ink focus:outline-none focus:ring-1 focus:ring-neg"
            onKeyDown={(e) => e.key === "Enter" && token.trim() && kill.mutate()}
          />
          {kill.error && (
            <p className="text-xs text-neg">
              {(kill.error as { message?: string })?.message ?? "Kill failed"}
            </p>
          )}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="ghost" size="sm" onClick={onClose}>Cancel</Button>
            <Button
              variant="danger"
              size="sm"
              disabled={!token.trim() || kill.isPending}
              onClick={() => kill.mutate()}
            >
              {kill.isPending ? "Killing…" : "Kill now"}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

// ── SAFE-mode panel (#6) ──────────────────────────────────────────────────────

function SafeModePanel({ reason }: { reason: string | null }) {
  const qc = useQueryClient();
  const [adoptOpen, setAdoptOpen] = useState(false);

  const squareoff = useMutation({
    mutationFn: () => apiPost("/engine/reconcile/square-off"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["engine-status"] }),
  });
  const resume = useMutation({
    mutationFn: () => apiPost("/engine/resume"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["engine-status"] }),
  });

  return (
    <div className="rounded border border-neg bg-neg-bg">
      {/* Header */}
      <div className="flex items-center gap-2 border-b border-neg/30 px-4 py-3">
        <span className="text-sm font-bold text-neg">⚠ SAFE MODE — Operator action required</span>
      </div>

      {/* Detail */}
      <div className="px-4 py-3">
        <p className="mb-3 text-xs text-ink-soft">
          {reason ?? "A position mismatch was detected between the engine and the broker. The engine will not place new orders until this is resolved."}
        </p>

        <div className="mb-4 rounded border border-neg/20 bg-surface p-3">
          <div className="mb-2 text-2xs font-semibold uppercase tracking-wide text-neg">Recovery options</div>
          <div className="space-y-2 text-xs text-ink-soft">
            <div>
              <span className="font-medium text-ink">Adopt position</span> — tell the engine to accept the broker&apos;s actual position. Use this when the position exists and you want the engine to manage it.
            </div>
            <div>
              <span className="font-medium text-ink">Square off now</span> — close any broker-side position and clear engine state. Use this when you want to exit cleanly.
            </div>
            <div>
              <span className="font-medium text-ink">Resume</span> — re-enter normal mode without changing positions. Safe only when engine and broker are both flat.
            </div>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" size="sm" onClick={() => setAdoptOpen(true)}>
            Adopt position
          </Button>
          <Button
            variant="ghost"
            size="sm"
            disabled={squareoff.isPending}
            onClick={() => squareoff.mutate()}
          >
            {squareoff.isPending ? "Squaring off…" : "Square off now"}
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={resume.isPending}
            onClick={() => resume.mutate()}
          >
            {resume.isPending ? "Resuming…" : "Resume (flat)"}
          </Button>
        </div>

        {adoptOpen && (
          <AdoptForm onClose={() => setAdoptOpen(false)} onSuccess={() => {
            setAdoptOpen(false);
            qc.invalidateQueries({ queryKey: ["engine-status"] });
          }} />
        )}
      </div>
    </div>
  );
}

function AdoptForm({ onClose, onSuccess }: { onClose: () => void; onSuccess: () => void }) {
  const [side, setSide] = useState("BUY");
  const [qty, setQty] = useState(1);
  const [avgPrice, setAvgPrice] = useState(0);

  const adopt = useMutation({
    mutationFn: () => apiPost("/engine/reconcile/adopt", { side, qty, avg_price: avgPrice }),
    onSuccess,
  });

  return (
    <div className="mt-3 rounded border border-line bg-surface p-3">
      <p className="mb-2 text-2xs text-ink-muted">
        Enter the actual broker position to adopt. Engine pos.vars will start fresh.
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <div>
          <label className="block text-2xs text-ink-muted">Side</label>
          <select
            value={side}
            onChange={(e) => setSide(e.target.value)}
            className="rounded border border-line bg-surface-alt px-2 py-1 text-xs text-ink"
          >
            <option value="BUY">BUY (Long)</option>
            <option value="SELL">SELL (Short)</option>
          </select>
        </div>
        <div>
          <label className="block text-2xs text-ink-muted">Qty</label>
          <input
            type="number"
            min={1}
            value={qty}
            onChange={(e) => setQty(Number(e.target.value))}
            className="w-20 rounded border border-line bg-surface-alt px-2 py-1 text-xs text-ink"
          />
        </div>
        <div>
          <label className="block text-2xs text-ink-muted">Avg price</label>
          <input
            type="number"
            step={0.05}
            value={avgPrice}
            onChange={(e) => setAvgPrice(Number(e.target.value))}
            className="w-24 rounded border border-line bg-surface-alt px-2 py-1 text-xs text-ink"
          />
        </div>
        <Button size="sm" disabled={adopt.isPending} onClick={() => adopt.mutate()}>
          {adopt.isPending ? "Adopting…" : "Adopt"}
        </Button>
        <Button variant="ghost" size="sm" onClick={onClose}>Cancel</Button>
      </div>
      {adopt.error && (
        <p className="mt-1 text-2xs text-neg">
          {(adopt.error as { message?: string })?.message ?? "Failed to adopt"}
        </p>
      )}
    </div>
  );
}

// ── Phase bar (#1) ────────────────────────────────────────────────────────────

function PhaseBar({
  status,
  onStart,
  onKill,
}: {
  status: EngineStatus;
  onStart: () => void;
  onKill: () => void;
}) {
  const qc = useQueryClient();
  const { wsConnected } = useEngineStore();
  const phase = status.phase;
  const meta = PHASE_META[phase] ?? PHASE_META.idle;

  const stop = useMutation({
    mutationFn: () => apiPost("/engine/stop"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["engine-status"] }),
  });

  const isRunning = status.running;
  const stratName = status.strategy?.split(".").pop() ?? status.strategy ?? "—";

  return (
    <div className="flex items-center justify-between rounded border border-line bg-surface px-4 py-2.5">
      {/* Left: phase indicator + details */}
      <div className="flex flex-wrap items-center gap-3">
        <Badge tone={meta.tone} dot={meta.dot}>
          {meta.label}
        </Badge>
        {isRunning && (
          <>
            <span className="text-xs font-medium text-ink">{stratName}</span>
            <span className="text-2xs text-ink-muted">run #{status.run_id}</span>
          </>
        )}
        {!isRunning && meta.description && (
          <span className="text-2xs text-ink-muted">{meta.description}</span>
        )}
        <span className={`text-2xs ${wsConnected ? "text-pos" : "text-ink-muted"}`}>
          {wsConnected ? "● WS live" : "● WS reconnecting…"}
        </span>
      </div>

      {/* Right: action buttons */}
      <div className="flex gap-2">
        {!isRunning && phase !== "safe_mode" && (
          <Button size="sm" onClick={onStart}>Start Engine</Button>
        )}
        {isRunning && (
          <>
            <Button variant="ghost" size="sm" disabled={stop.isPending} onClick={() => stop.mutate()}>
              {stop.isPending ? "Stopping…" : "Stop"}
            </Button>
            <Button variant="danger" size="sm" onClick={onKill}>
              ⚡ Kill
            </Button>
          </>
        )}
        {status.halted && (
          <Button size="sm" onClick={onStart}>Restart</Button>
        )}
      </div>
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export function CockpitPage() {
  const { status: wsStatus, setStatus, position } = useEngineStore();
  const [startOpen, setStartOpen] = useState(false);
  const [killOpen, setKillOpen] = useState(false);

  const { data: apiStatus } = useQuery<EngineStatus>({
    queryKey: ["engine-status"],
    queryFn: () => apiGet<EngineStatus>("/engine/status"),
    refetchInterval: 10_000,
  });

  useEffect(() => {
    if (apiStatus) setStatus(apiStatus);
  }, [apiStatus, setStatus]);

  const status = apiStatus ?? wsStatus;

  // Kite prompt — only show if idle and not connected
  const showKitePrompt = status.phase === "idle" && !status.kite_connected;

  function fmtPnl(v: number) {
    const sign = v > 0 ? "+" : "";
    return `${sign}₹${Math.abs(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }

  const dayPnl = position.pnl;
  const pnlTone = dayPnl > 0 ? "pos" : dayPnl < 0 ? "neg" : "default";

  return (
    <div className="mx-auto max-w-6xl space-y-3">
      {/* SAFE-mode recovery panel (#6) */}
      {status.safe_mode && <SafeModePanel reason={status.safe_mode_reason} />}

      {/* Phase bar (#1) */}
      <PhaseBar
        status={status}
        onStart={() => setStartOpen(true)}
        onKill={() => setKillOpen(true)}
      />

      {/* Stat strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <StatTile
          label="Day P&L"
          value={status.running ? fmtPnl(dayPnl) : "—"}
          sub="realized + open"
          tone={status.running ? pnlTone : "default"}
        />
        <StatTile
          label="Realized"
          value={status.running ? fmtPnl(position.realisedPnl) : "—"}
          tone={status.running && position.realisedPnl !== 0 ? (position.realisedPnl > 0 ? "pos" : "neg") : "default"}
        />
        <StatTile
          label="LTP"
          value={status.running && position.ltp > 0 ? `₹${position.ltp.toFixed(2)}` : "—"}
        />
        <StatTile
          label="In position"
          value={status.running ? (position.in_position ? "Yes" : "Flat") : "—"}
        />
        <StatTile
          label="Mode"
          value={status.running ? (status.mode ?? "—") : "—"}
        />
        <StatTile
          label="Strategy"
          value={status.running ? (status.strategy?.split(".").pop() ?? "—") : "—"}
        />
      </div>

      {/* Kite connect prompt */}
      {showKitePrompt && (
        <Card>
          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="text-sm font-medium text-ink">Connect Zerodha Kite to begin</div>
              <p className="mt-0.5 text-xs text-ink-muted">
                The day&apos;s access token is required for market data and order execution.
              </p>
            </div>
            <Link to="/connect">
              <Button size="sm">Login to Kite</Button>
            </Link>
          </div>
        </Card>
      )}

      {/* Halted notice */}
      {status.halted && !status.running && (
        <div className="rounded border border-neg/40 bg-neg-bg px-4 py-3 text-xs text-neg">
          Engine halted — daily loss limit reached ({status.halt_reason}).
          You can restart the engine for a new session.
        </div>
      )}

      {/* Main grid */}
      <div className="grid gap-3 lg:grid-cols-2">
        <PositionCard runId={status.run_id} />
        <ActivityFeed />
      </div>

      {/* Scheduled runs */}
      <ScheduledRunsPanel />

      {/* Modals */}
      <StartModal open={startOpen} onClose={() => setStartOpen(false)} />
      {killOpen && <KillDialog onClose={() => setKillOpen(false)} />}
    </div>
  );
}
