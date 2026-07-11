import { useQuery } from "@tanstack/react-query";
import {
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiGet } from "../../lib/api";
import { Badge } from "../../components/ui/Badge";

// ── Types ─────────────────────────────────────────────────────────────────────

interface ChartPoint {
  time: string;
  price: number;
  trail_stop: number | null;
  is_entry: boolean;
  is_exit: boolean;
}

interface ChartData {
  trade_id: number;
  session_date: string;
  direction: string;
  entry_time: string;
  entry_price: number;
  exit_time: string | null;
  exit_price: number | null;
  exit_reason: string | null;
  pnl: number | null;
  qty: number;
  opening_reference: number | null;
  best_fav_pct: number | null;
  chart: ChartPoint[];
}

interface Props {
  btId: number;
  tradeId: number;
  sessionDate: string;
  onClose: () => void;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function fmt(v: number, d = 2) {
  return v.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
}

function fmtReason(r: string | null) {
  if (!r) return "—";
  if (r === "trailing_reversal") return "Trailing stop";
  if (r === "forced_squareoff") return "Forced 15:15";
  return r;
}

// Custom dot: render a circle only for entry/exit points
function EntryExitDot(props: {
  cx?: number; cy?: number; payload?: ChartPoint; direction: string;
}) {
  const { cx, cy, payload, direction } = props;
  if (!cx || !cy || !payload) return null;
  if (payload.is_entry) {
    const isShort = direction === "SHORT";
    return (
      <g>
        <circle cx={cx} cy={cy} r={5} fill={isShort ? "var(--neg)" : "var(--pos)"} stroke="var(--surface)" strokeWidth={1.5} />
      </g>
    );
  }
  if (payload.is_exit) {
    return (
      <g>
        <rect x={cx - 4} y={cy - 4} width={8} height={8} fill="var(--brand)" stroke="var(--surface)" strokeWidth={1.5} />
      </g>
    );
  }
  return null;
}

// ── Chart ──────────────────────────────────────────────────────────────────────

function IntradayChart({ data, direction }: { data: ChartData; direction: string }) {
  const { chart, entry_price, exit_price, opening_reference } = data;

  if (!chart.length) {
    return (
      <div className="flex h-40 items-center justify-center text-xs text-ink-muted">
        No minute candles available.
      </div>
    );
  }

  const prices = chart.map((d) => d.price);
  const trails = chart.map((d) => d.trail_stop).filter((v): v is number => v != null);
  const allValues = [...prices, ...trails];
  if (opening_reference) allValues.push(opening_reference);
  if (entry_price) allValues.push(entry_price);
  if (exit_price) allValues.push(exit_price);

  const minY = Math.min(...allValues) * 0.9995;
  const maxY = Math.max(...allValues) * 1.0005;

  // Show only a subset of x-axis labels to avoid crowding
  const xTicks = chart
    .filter((_, i) => i % 15 === 0 || i === chart.length - 1)
    .map((d) => d.time);

  return (
    <ResponsiveContainer width="100%" height={260}>
      <ComposedChart data={chart} margin={{ top: 4, right: 12, left: 0, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" />
        <XAxis
          dataKey="time"
          tick={{ fontSize: 10, fill: "var(--ink-muted)" }}
          tickLine={false}
          ticks={xTicks}
          interval="preserveStartEnd"
        />
        <YAxis
          tick={{ fontSize: 10, fill: "var(--ink-muted)" }}
          tickLine={false}
          axisLine={false}
          domain={[minY, maxY]}
          tickFormatter={(v: number) => fmt(v, 1)}
          width={56}
        />
        <Tooltip
          content={({ active, payload, label }) => {
            if (!active || !payload?.length) return null;
            const p = payload[0]?.payload as ChartPoint;
            return (
              <div
                style={{
                  background: "var(--surface)",
                  border: "1px solid var(--line)",
                  borderRadius: 3,
                  fontSize: 11,
                  padding: "6px 10px",
                  color: "var(--ink)",
                }}
              >
                <div className="font-medium">{label}</div>
                <div>Price: ₹{fmt(p.price)}</div>
                {p.trail_stop != null && (
                  <div style={{ color: "var(--warn, #f59e0b)" }}>
                    Trail stop: ₹{fmt(p.trail_stop)}
                  </div>
                )}
                {p.is_entry && <div style={{ color: "var(--pos)" }}>Entry</div>}
                {p.is_exit && <div style={{ color: "var(--brand)" }}>Exit</div>}
              </div>
            );
          }}
        />

        {/* Opening reference line */}
        {opening_reference != null && (
          <ReferenceLine
            y={opening_reference}
            stroke="var(--ink-muted)"
            strokeDasharray="4 4"
            strokeWidth={1}
            label={{ value: "Open ref", position: "insideTopRight", fontSize: 9, fill: "var(--ink-muted)" }}
          />
        )}

        {/* Price line */}
        <Line
          type="monotone"
          dataKey="price"
          stroke="var(--brand)"
          strokeWidth={1.5}
          dot={(props) => (
            <EntryExitDot {...props} direction={direction} />
          )}
          activeDot={false}
          isAnimationActive={false}
        />

        {/* Trailing stop step line */}
        <Line
          type="stepAfter"
          dataKey="trail_stop"
          stroke="#f59e0b"
          strokeWidth={1.5}
          strokeDasharray="5 3"
          dot={false}
          activeDot={false}
          isAnimationActive={false}
          connectNulls={false}
        />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

// ── Panel ──────────────────────────────────────────────────────────────────────

export function DayDetailPanel({ btId, tradeId, sessionDate, onClose }: Props) {
  const { data, isLoading, error } = useQuery<ChartData>({
    queryKey: ["bt-session-chart", btId, tradeId],
    queryFn: () => apiGet<ChartData>(`/backtest/${btId}/sessions/${tradeId}/chart`),
    retry: false,
  });

  const isShort = data?.direction === "SHORT";
  const pnlPositive = (data?.pnl ?? 0) >= 0;

  return (
    <div className="mt-1 rounded border border-brand bg-surface">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-line px-3 py-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold text-ink">{sessionDate}</span>
          {data && (
            <Badge tone={isShort ? "neg" : "pos"}>{data.direction}</Badge>
          )}
          {data?.exit_reason && (
            <span className="text-2xs text-ink-muted">{fmtReason(data.exit_reason)}</span>
          )}
        </div>
        <button
          onClick={onClose}
          className="rounded p-0.5 text-ink-muted hover:bg-surface-hover hover:text-ink"
          aria-label="Close"
        >
          ✕
        </button>
      </div>

      {/* Loading / Error states */}
      {isLoading && (
        <div className="flex h-24 items-center justify-center gap-2 text-xs text-ink-muted">
          <span className="animate-spin">⟳</span> Loading intraday data…
        </div>
      )}

      {error && (
        <div className="px-3 py-2 text-xs text-neg">
          {(error as { message?: string }).message ?? "Could not load chart data"}
        </div>
      )}

      {data && !isLoading && (
        <>
          {/* Trade summary bar */}
          <div className="flex flex-wrap gap-x-4 gap-y-1 border-b border-line px-3 py-2 text-2xs text-ink-muted">
            {data.opening_reference != null && (
              <span>Opening ref <span className="text-ink">₹{fmt(data.opening_reference)}</span></span>
            )}
            <span>
              Entry <span className="text-ink">{data.entry_time}</span> @ <span className="text-ink">₹{fmt(data.entry_price)}</span>
            </span>
            {data.exit_time && data.exit_price != null && (
              <span>
                Exit <span className="text-ink">{data.exit_time}</span> @ <span className="text-ink">₹{fmt(data.exit_price)}</span>
              </span>
            )}
            <span>Qty <span className="text-ink">{data.qty}</span></span>
            {data.pnl != null && (
              <span className={pnlPositive ? "text-pos font-medium" : "text-neg font-medium"}>
                P&L {pnlPositive ? "+" : ""}₹{fmt(Math.abs(data.pnl))}
              </span>
            )}
            {data.best_fav_pct != null && (
              <span>Peak move <span className="text-ink">{data.best_fav_pct.toFixed(2)}%</span></span>
            )}
          </div>

          {/* Chart */}
          <div className="px-2 py-2">
            <IntradayChart data={data} direction={data.direction} />
          </div>

          {/* Legend */}
          <div className="flex gap-4 border-t border-line px-3 py-1.5 text-2xs text-ink-muted">
            <span className="flex items-center gap-1">
              <span className="inline-block h-0.5 w-4 bg-brand" /> Price
            </span>
            <span className="flex items-center gap-1">
              <span className="inline-block h-0.5 w-4 border-t border-dashed border-amber-500" /> Trail stop
            </span>
            <span className="flex items-center gap-1">
              <span className="inline-block h-2 w-2 rounded-full bg-pos" />
              Entry
            </span>
            <span className="flex items-center gap-1">
              <span className="inline-block h-2 w-2 bg-brand" />
              Exit
            </span>
          </div>
        </>
      )}
    </div>
  );
}
