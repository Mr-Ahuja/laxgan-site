/**
 * Dual-view strategy param editor — shared between BacktestPage and StartModal.
 *
 * Fields view: each param key as a labelled input with type-appropriate control.
 * Raw JSON view: plain textarea, live-parses back to the fields view.
 * Modified fields are highlighted with a brand border and a ↩ reset button.
 */

import { useEffect, useRef, useState } from "react";

export type ParamMap = Record<string, unknown>;

const FIELD_CLS =
  "flex-1 rounded border px-2 py-1 font-mono text-xs text-ink focus:outline-none focus:ring-1 focus:ring-brand";
const TA_CLS =
  "w-full rounded border border-line bg-surface-alt px-2.5 py-1.5 font-mono text-xs text-ink placeholder:text-ink-muted focus:outline-none focus:ring-1 focus:ring-brand";

export function ParamEditor({
  defaults,
  value,
  onChange,
  loading = false,
}: {
  defaults: ParamMap;
  value: ParamMap;
  onChange: (v: ParamMap) => void;
  loading?: boolean;
}) {
  const [rawMode, setRawMode] = useState(false);
  const [rawText, setRawText] = useState(() => JSON.stringify(value, null, 2));
  const [rawErr, setRawErr] = useState("");
  const prevValueRef = useRef(value);

  // Sync textarea when the parent resets value (strategy switch)
  useEffect(() => {
    if (prevValueRef.current !== value) {
      prevValueRef.current = value;
      setRawText(JSON.stringify(value, null, 2));
      setRawErr("");
    }
  }, [value]);

  function applyRaw(text: string) {
    setRawText(text);
    try {
      const parsed = JSON.parse(text);
      setRawErr("");
      onChange(parsed);
      prevValueRef.current = parsed;
    } catch {
      setRawErr("Invalid JSON");
    }
  }

  function applyField(key: string, raw: string) {
    const def = defaults[key];
    let coerced: unknown = raw;
    if (typeof def === "number") coerced = raw === "" ? 0 : parseFloat(raw);
    else if (typeof def === "boolean") coerced = raw === "true";
    const next = { ...value, [key]: coerced };
    onChange(next);
    prevValueRef.current = next;
    setRawText(JSON.stringify(next, null, 2));
  }

  const keys = Object.keys(defaults);

  if (loading) {
    return (
      <div className="rounded border border-line bg-surface-alt p-2 space-y-1.5">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="flex items-center gap-2">
            <div className="h-4 w-36 animate-pulse rounded bg-line" />
            <div className="h-6 flex-1 animate-pulse rounded bg-line" />
          </div>
        ))}
      </div>
    );
  }

  return (
    <div>
      {/* Header row with Raw toggle */}
      <div className="mb-1 flex items-center justify-between">
        <span className="text-2xs font-medium uppercase tracking-wide text-ink-muted">
          Strategy params
        </span>
        {keys.length > 0 && (
          <button
            type="button"
            onClick={() => {
              if (!rawMode) setRawText(JSON.stringify(value, null, 2));
              setRawMode((m) => !m);
            }}
            className="text-2xs font-medium text-brand hover:underline"
          >
            {rawMode ? "← Fields" : "Raw JSON →"}
          </button>
        )}
      </div>

      {rawMode ? (
        <>
          <textarea
            value={rawText}
            onChange={(e) => applyRaw(e.target.value)}
            rows={Math.max(4, keys.length + 1)}
            className={`${TA_CLS} ${rawErr ? "border-neg" : ""}`}
            spellCheck={false}
          />
          {rawErr && <p className="mt-0.5 text-2xs text-neg">{rawErr}</p>}
        </>
      ) : (
        <div className="rounded border border-line bg-surface-alt p-2 space-y-1.5">
          {keys.length === 0 && (
            <p className="text-2xs italic text-ink-muted">
              This strategy has no configurable params.
            </p>
          )}
          {keys.map((key) => {
            const def = defaults[key];
            const cur = key in value ? value[key] : def;
            const isNum = typeof def === "number";
            const isBool = typeof def === "boolean";
            const isModified = String(cur) !== String(def);
            return (
              <div key={key} className="flex items-center gap-2">
                <label
                  className="w-40 shrink-0 font-mono text-2xs text-ink-muted"
                  title={`Default: ${JSON.stringify(def)}`}
                >
                  {key}
                </label>
                {isBool ? (
                  <select
                    value={String(cur)}
                    onChange={(e) => applyField(key, e.target.value)}
                    className={`${FIELD_CLS} border-line bg-surface`}
                  >
                    <option value="true">true</option>
                    <option value="false">false</option>
                  </select>
                ) : (
                  <input
                    type={isNum ? "number" : "text"}
                    value={String(cur ?? "")}
                    step={isNum && Math.abs(def as number) < 1 ? "0.01" : "1"}
                    onChange={(e) => applyField(key, e.target.value)}
                    className={`${FIELD_CLS} ${
                      isModified ? "border-brand bg-brand-bg" : "border-line bg-surface"
                    }`}
                  />
                )}
                {isModified && (
                  <button
                    type="button"
                    title={`Reset to default (${JSON.stringify(def)})`}
                    onClick={() => applyField(key, String(def))}
                    className="shrink-0 text-2xs text-ink-muted hover:text-ink"
                  >
                    ↩
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
