import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiDelete, apiGet } from "../../lib/api";
import { Badge } from "../../components/ui/Badge";
import { Card } from "../../components/ui/Card";

interface ScheduledRun {
  id: number;
  strategy: string;
  instrument: string | null;
  mode: string;
  execution_mode: string;
  scheduled_date: string;
  status: "pending" | "triggered" | "cancelled" | "failed";
  created_at: string;
  triggered_at: string | null;
  run_id: number | null;
  notes: string | null;
}

function statusTone(s: ScheduledRun["status"]): "warn" | "pos" | "muted" | "neg" {
  if (s === "pending") return "warn";
  if (s === "triggered") return "pos";
  if (s === "failed") return "neg";
  return "muted";
}

export function ScheduledRunsPanel() {
  const qc = useQueryClient();

  const { data: schedules } = useQuery<ScheduledRun[]>({
    queryKey: ["schedules"],
    queryFn: () => apiGet<ScheduledRun[]>("/engine/schedules"),
    refetchInterval: 30_000,
  });

  const cancel = useMutation({
    mutationFn: (id: number) => apiDelete(`/engine/schedules/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["schedules"] }),
  });

  const rows = schedules ?? [];
  const pending = rows.filter((r) => r.status === "pending");
  const history = rows.filter((r) => r.status !== "pending");

  if (!rows.length) return null;

  return (
    <Card title={`Scheduled Runs (${pending.length} pending)`}>
      {!rows.length && (
        <p className="text-xs text-ink-muted">No scheduled runs yet.</p>
      )}

      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-xs border-collapse">
            <thead>
              <tr className="border-b border-line text-2xs uppercase tracking-wide text-ink-muted">
                <th className="py-1.5 pr-3 text-left font-medium">Date</th>
                <th className="py-1.5 pr-3 text-left font-medium">Strategy</th>
                <th className="py-1.5 pr-3 text-left font-medium">Instrument</th>
                <th className="py-1.5 pr-3 text-left font-medium">Mode</th>
                <th className="py-1.5 pr-3 text-left font-medium">Execution</th>
                <th className="py-1.5 pr-3 text-left font-medium">Status</th>
                <th className="py-1.5 text-right font-medium">Action</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="border-b border-line last:border-0">
                  <td className="py-1.5 pr-3 font-mono text-ink">{r.scheduled_date}</td>
                  <td className="py-1.5 pr-3 text-ink max-w-[180px] truncate" title={r.strategy}>
                    {r.strategy.split(".").pop()}
                    <span className="ml-1 text-2xs text-ink-muted">{r.strategy.split(".")[0]}</span>
                  </td>
                  <td className="py-1.5 pr-3 font-mono text-ink-muted">
                    {r.instrument ?? <span className="italic">strategy default</span>}
                  </td>
                  <td className="py-1.5 pr-3">
                    <Badge tone={r.mode === "live" ? "neg" : "brand"}>{r.mode}</Badge>
                  </td>
                  <td className="py-1.5 pr-3">
                    <span className="font-mono text-2xs text-ink-muted">
                      {r.execution_mode === "tick" ? "every tick" : "candle"}
                    </span>
                  </td>
                  <td className="py-1.5 pr-3">
                    <Badge tone={statusTone(r.status)}>{r.status}</Badge>
                    {r.status === "triggered" && r.run_id && (
                      <span className="ml-1 text-2xs text-ink-muted">run #{r.run_id}</span>
                    )}
                    {r.status === "failed" && r.notes && (
                      <span className="ml-1 text-2xs text-neg" title={r.notes}>⚠</span>
                    )}
                  </td>
                  <td className="py-1.5 text-right">
                    {r.status === "pending" && (
                      <button
                        onClick={() => cancel.mutate(r.id)}
                        disabled={cancel.isPending}
                        className="text-2xs text-ink-muted hover:text-neg"
                        title="Cancel this scheduled run"
                      >
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* History footer */}
      {history.length > 0 && (
        <p className="mt-2 text-2xs text-ink-muted">
          {history.length} past {history.length === 1 ? "entry" : "entries"} (triggered / cancelled).
        </p>
      )}
    </Card>
  );
}
