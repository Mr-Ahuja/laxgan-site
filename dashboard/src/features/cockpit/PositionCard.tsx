import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPost } from "../../lib/api";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { useEngineStore } from "../../stores/engineStore";

interface TradeDetail {
  id: number;
  symbol: string;
  side: string;
  qty: number;
  entry_price: number;
  entry_at: string;
  status: string;
  mode: string;
}

interface TradeVarEntry {
  key: string;
  value: unknown;
}

function fmt(v: number, decimals = 2) {
  return v.toLocaleString("en-IN", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function fmtPnl(v: number) {
  const sign = v >= 0 ? "+" : "";
  return `${sign}₹${fmt(Math.abs(v))}`;
}

function fmtDuration(isoStart: string) {
  const secs = Math.floor((Date.now() - new Date(isoStart).getTime()) / 1000);
  if (secs < 60) return `${secs}s`;
  const m = Math.floor(secs / 60);
  if (m < 60) return `${m}m ${secs % 60}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

function fmtTickAge(isoTs: string | null) {
  if (!isoTs) return "—";
  const secs = Math.floor((Date.now() - new Date(isoTs).getTime()) / 1000);
  if (secs < 2) return "live";
  if (secs < 60) return `${secs}s ago`;
  return `${Math.floor(secs / 60)}m ago`;
}

// ── Square-off confirmation ───────────────────────────────────────────────────

function SquareOffButton() {
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);

  const stop = useMutation({
    mutationFn: () => apiPost("/engine/stop"),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["engine-status"] });
      setConfirm(false);
    },
  });

  if (!confirm) {
    return (
      <Button variant="ghost" size="sm" onClick={() => setConfirm(true)}>
        Square off &amp; stop
      </Button>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <span className="text-2xs text-neg">Stop engine + close position?</span>
      <Button
        variant="danger"
        size="sm"
        disabled={stop.isPending}
        onClick={() => stop.mutate()}
      >
        {stop.isPending ? "Stopping…" : "Yes, stop"}
      </Button>
      <Button variant="ghost" size="sm" onClick={() => setConfirm(false)}>
        No
      </Button>
    </div>
  );
}

// ── Risk status strip (#5) ────────────────────────────────────────────────────

function RiskStrip() {
  const { position, status } = useEngineStore();

  if (!status.running) return null;

  const used = Math.abs(position.realisedPnl < 0 ? position.realisedPnl : 0);
  const limit = position.dailyLossLimit;
  const remaining = limit - used;
  const pct = limit > 0 ? Math.min((used / limit) * 100, 100) : 0;
  const atRisk = pct > 70;

  return (
    <div className="rounded border border-line bg-surface-alt p-3">
      <div className="mb-1.5 flex items-center justify-between">
        <span className="text-2xs font-medium uppercase tracking-wide text-ink-muted">
          Risk status
        </span>
        {position.squareoffTime && (
          <span className="text-2xs text-ink-muted">
            Square-off: {position.squareoffTime} IST
          </span>
        )}
      </div>

      {position.dailyLossHalted ? (
        <p className="text-xs font-medium text-neg">Daily loss limit reached — engine halted</p>
      ) : (
        <div className="space-y-1">
          <div className="flex items-center justify-between text-2xs">
            <span className="text-ink-muted">Daily loss used</span>
            <span className={atRisk ? "font-medium text-neg" : "text-ink"}>
              ₹{fmt(used)} / ₹{fmt(limit)}
            </span>
          </div>
          <div className="h-1 w-full overflow-hidden rounded bg-surface">
            <div
              className={`h-full rounded transition-all ${atRisk ? "bg-neg" : "bg-brand"}`}
              style={{ width: `${pct}%` }}
            />
          </div>
          <div className="text-right text-2xs text-ink-muted">
            ₹{fmt(remaining)} remaining
          </div>
        </div>
      )}
    </div>
  );
}

// ── Main position card ────────────────────────────────────────────────────────

export function PositionCard({ runId }: { runId: number | null }) {
  const { position, status } = useEngineStore();
  const [, tick] = useState(0);

  // Re-render every second to update duration clock + tick age
  useEffect(() => {
    const id = setInterval(() => tick((n) => n + 1), 1_000);
    return () => clearInterval(id);
  }, []);

  const { data: trades } = useQuery<TradeDetail[]>({
    queryKey: ["open-trades", runId],
    queryFn: () => apiGet(`/engine/trades?run_id=${runId}&status=open`),
    enabled: position.in_position && runId != null,
    refetchInterval: 5_000,
  });

  const trade = trades?.[0] ?? null;
  const pnlTone = position.pnl >= 0 ? "text-pos" : "text-neg";
  const pnlBg = position.pnl >= 0 ? "bg-pos-bg" : "bg-neg-bg";

  if (!position.in_position) {
    return (
      <Card
        title="Position"
        actions={status.running ? (
          <span className="flex items-center gap-1.5 text-2xs text-ink-muted">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-pos" />
            Last tick: {fmtTickAge(position.lastTickTs)}
          </span>
        ) : undefined}
      >
        <div className="space-y-3">
          <div className="flex h-20 items-center justify-center text-xs text-ink-muted">
            Flat — no open position
          </div>
          <RiskStrip />
        </div>
      </Card>
    );
  }

  return (
    <Card
      title="Position"
      actions={
        <span className="flex items-center gap-1.5 text-2xs text-ink-muted">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-pos" />
          Last tick: {fmtTickAge(position.lastTickTs)}
        </span>
      }
    >
      {/* Header row */}
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="text-sm font-semibold text-ink">{trade?.symbol ?? "—"}</span>
          {trade && (
            <Badge tone={trade.side === "BUY" ? "brand" : "neg"}>
              {trade.side === "BUY" ? "LONG" : "SHORT"}
            </Badge>
          )}
        </div>
        {trade && (
          <span className="text-2xs text-ink-muted">{fmtDuration(trade.entry_at)} ago</span>
        )}
      </div>

      {/* P&L strip */}
      <div className={`mb-3 rounded px-3 py-2 ${pnlBg}`}>
        <div className={`num text-xl font-bold leading-tight ${pnlTone}`}>
          {fmtPnl(position.pnl)}
        </div>
        {trade && (
          <div className="mt-0.5 text-2xs text-ink-muted">
            Entry ₹{fmt(trade.entry_price)} · LTP ₹{fmt(position.ltp)} · Qty {trade.qty}
          </div>
        )}
      </div>

      {/* Metrics grid */}
      <div className="mb-3 grid grid-cols-3 gap-2 text-center">
        <div className="rounded border border-line p-2">
          <div className="text-2xs text-ink-muted">LTP</div>
          <div className="num text-sm font-semibold text-ink">{fmt(position.ltp)}</div>
        </div>
        <div className="rounded border border-line p-2">
          <div className="text-2xs text-ink-muted">Entry</div>
          <div className="num text-sm font-semibold text-ink">{fmt(trade?.entry_price ?? 0)}</div>
        </div>
        <div className="rounded border border-line p-2">
          <div className="text-2xs text-ink-muted">Qty</div>
          <div className="num text-sm font-semibold text-ink">{trade?.qty ?? 0}</div>
        </div>
      </div>

      {/* Risk status */}
      <div className="mb-3">
        <RiskStrip />
      </div>

      {/* Square-off button */}
      <div className="mb-3">
        <SquareOffButton />
      </div>

      {/* pos.vars table */}
      <VarsTable runId={runId} tradeId={trade?.id ?? null} />
    </Card>
  );
}

function VarsTable({ runId, tradeId }: { runId: number | null; tradeId: number | null }) {
  const { data: vars } = useQuery<TradeVarEntry[]>({
    queryKey: ["trade-vars", tradeId],
    queryFn: () => apiGet(`/engine/trades/${tradeId}/vars`),
    enabled: tradeId != null && runId != null,
    refetchInterval: 2_000,
  });

  if (!vars?.length) return null;

  return (
    <div>
      <div className="mb-1 text-2xs font-medium uppercase tracking-wide text-ink-muted">
        pos.vars
      </div>
      <table className="w-full text-xs">
        <tbody>
          {vars.map((v) => (
            <tr key={v.key} className="border-t border-line">
              <td className="py-0.5 pr-3 font-medium text-ink-soft">{v.key}</td>
              <td className="num py-0.5 text-right text-ink">
                {typeof v.value === "number" ? v.value.toFixed(2) : String(v.value)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
