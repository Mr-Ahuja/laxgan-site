export type AnalyticsType = "performance" | "trades" | "ohlc";

const ITEMS: { key: AnalyticsType; label: string; description: string }[] = [
  {
    key: "performance",
    label: "Performance",
    description: "Equity curve, daily P&L, metrics",
  },
  {
    key: "trades",
    label: "Trade Log",
    description: "Per-trade breakdown and distribution",
  },
  {
    key: "ohlc",
    label: "OHLC Chart",
    description: "Daily candlestick for any stock",
  },
];

export function AnalyticsRail({
  activeType,
  onTypeChange,
}: {
  activeType: AnalyticsType;
  onTypeChange: (t: AnalyticsType) => void;
}) {
  return (
    <aside className="flex w-[260px] shrink-0 flex-col border-r border-line bg-surface">
      {/* Header */}
      <div className="border-b border-line/40 px-3 py-2.5">
        <span className="text-2xs font-semibold uppercase tracking-wide text-ink-muted">
          View
        </span>
      </div>

      {/* Nav items */}
      <nav className="flex-1 py-1">
        {ITEMS.map(({ key, label, description }) => (
          <button
            key={key}
            onClick={() => onTypeChange(key)}
            className={`w-full border-l-2 px-3 py-2.5 text-left transition-colors ${
              activeType === key
                ? "border-brand bg-brand-bg"
                : "border-transparent hover:bg-surface-hover"
            }`}
          >
            <div
              className={`text-xs font-medium ${
                activeType === key ? "text-brand" : "text-ink"
              }`}
            >
              {label}
            </div>
            <div className="mt-0.5 text-2xs text-ink-muted">{description}</div>
          </button>
        ))}
      </nav>
    </aside>
  );
}
