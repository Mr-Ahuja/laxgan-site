import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiGet } from "../../lib/api";
import { Badge } from "../../components/ui/Badge";
import { Card } from "../../components/ui/Card";

// ── Types ─────────────────────────────────────────────────────────────────────

interface Trade {
  id: number;
  run_id: number | null;
  symbol: string;
  side: string;
  qty: number;
  mode: string;
  entry_price: number;
  exit_price: number | null;
  pnl: number | null;
  entry_at: string | null;
  exit_at: string | null;
  exit_reason: string | null;
  duration_mins: number | null;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function fmtPnl(v: number | null): string {
  if (v == null) return "—";
  const sign = v >= 0 ? "+" : "";
  return `${sign}₹${Math.abs(v).toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function fmt2(v: number | null): string {
  if (v == null) return "—";
  return v.toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

// ── P&L distribution chart ────────────────────────────────────────────────────

function TradePnlChart({ trades }: { trades: Trade[] }) {
  const data = trades
    .filter((t) => t.pnl != null)
    .map((t, i) => ({ i: i + 1, pnl: t.pnl! }));

  if (!data.length) return null;

  const min = Math.min(0, ...data.map((d) => d.pnl));
  const max = Math.max(0, ...data.map((d) => d.pnl));

  return (
    <Card title="P&L per Trade">
      <ResponsiveContainer width="100%" height={140}>
        <BarChart data={data} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid
            strokeDasharray="3 3"
            stroke="var(--line)"
            vertical={false}
          />
          <XAxis
            dataKey="i"
            tick={{ fontSize: 9, fill: "var(--ink-muted)" }}
            tickLine={false}
            label={{
              value: "Trade #",
              position: "insideBottomRight",
              offset: -4,
              fontSize: 9,
              fill: "var(--ink-muted)",
            }}
          />
          <YAxis
            tick={{ fontSize: 9, fill: "var(--ink-muted)" }}
            tickLine={false}
            axisLine={false}
            tickFormatter={(v: number) =>
              `₹${v >= 0 ? "" : "-"}${Math.abs(v / 1000).toFixed(1)}k`
            }
            domain={[min * 1.15, max * 1.15]}
            width={52}
          />
          <Tooltip
            formatter={(v: unknown) => [fmtPnl(v as number), "Trade P&L"]}
            labelFormatter={(i) => `Trade #${i}`}
            contentStyle={{
              background: "var(--surface)",
              border: "1px solid var(--line)",
              borderRadius: 3,
              fontSize: 11,
              color: "var(--ink)",
            }}
          />
          <ReferenceLine y={0} stroke="var(--line-strong)" />
          <Bar dataKey="pnl" radius={[2, 2, 0, 0]} isAnimationActive={false}>
            {data.map((d, idx) => (
              <Cell
                key={idx}
                fill={d.pnl >= 0 ? "var(--pos)" : "var(--neg)"}
                fillOpacity={0.85}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </Card>
  );
}

// ── Trade table ───────────────────────────────────────────────────────────────

function TradeTable({ trades }: { trades: Trade[] }) {
  if (!trades.length) {
    return (
      <Card>
        <div className="flex h-20 items-center justify-center text-xs text-ink-muted">
          No closed trades match the current filter.
        </div>
      </Card>
    );
  }

  return (
    <Card title={`Trade Log (${trades.length})`}>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-line text-2xs uppercase tracking-wide text-ink-muted">
              <th className="py-1.5 pr-3 text-left font-medium">Exit</th>
              <th className="py-1.5 pr-3 text-left font-medium">Symbol</th>
              <th className="py-1.5 pr-3 text-left font-medium">Side</th>
              <th className="py-1.5 pr-3 text-right font-medium">Qty</th>
              <th className="py-1.5 pr-3 text-right font-medium">Entry</th>
              <th className="py-1.5 pr-3 text-right font-medium">Exit</th>
              <th className="py-1.5 pr-3 text-right font-medium">P&L</th>
              <th className="py-1.5 pr-3 text-right font-medium">Dur.</th>
              <th className="py-1.5 text-left font-medium">Reason</th>
            </tr>
          </thead>
          <tbody>
            {trades.map((t) => {
              const pnlPos = (t.pnl ?? 0) >= 0;
              const ticker = t.symbol.includes(":")
                ? t.symbol.split(":")[1]
                : t.symbol;
              return (
                <tr
                  key={t.id}
                  className="border-b border-line/50 last:border-0 hover:bg-surface-hover"
                >
                  <td className="py-1.5 pr-3 font-mono text-2xs text-ink-muted whitespace-nowrap">
                    {t.exit_at ?? "—"}
                  </td>
                  <td className="py-1.5 pr-3 font-mono text-xs font-medium text-ink">
                    {ticker}
                  </td>
                  <td className="py-1.5 pr-3">
                    <Badge tone={t.side === "BUY" ? "pos" : "neg"}>
                      {t.side}
                    </Badge>
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono text-ink-muted">
                    {t.qty}
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono text-ink">
                    {fmt2(t.entry_price)}
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono text-ink">
                    {fmt2(t.exit_price)}
                  </td>
                  <td
                    className={`py-1.5 pr-3 text-right font-mono font-medium ${
                      pnlPos ? "text-pos" : "text-neg"
                    }`}
                  >
                    {fmtPnl(t.pnl)}
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono text-ink-muted">
                    {t.duration_mins != null ? `${t.duration_mins}m` : "—"}
                  </td>
                  <td className="py-1.5 text-2xs text-ink-muted">
                    {t.exit_reason ?? "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

// ── Main export ───────────────────────────────────────────────────────────────

export function TradesView({ qs }: { qs: string }) {
  const { data: trades, isLoading } = useQuery<Trade[]>({
    queryKey: ["analytics-trades", qs],
    queryFn: () => apiGet<Trade[]>(`/analytics/trades?${qs}`),
  });

  if (isLoading) {
    return (
      <Card>
        <div className="flex h-20 items-center justify-center text-xs text-ink-muted">
          Loading trades…
        </div>
      </Card>
    );
  }

  const rows = trades ?? [];

  return (
    <div className="space-y-3">
      <TradePnlChart trades={rows} />
      <TradeTable trades={rows} />
    </div>
  );
}
