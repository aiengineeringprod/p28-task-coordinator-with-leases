import { useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { callApi, ApiError } from "./api";
import { formatTime } from "./format";
import type { AuditRow } from "./types";

/** Tenant-scoped audit events: actor, action, resource, policy version and outcome. */
export default function AuditTrail({ apiKey }: { apiKey: string }) {
  const [rows, setRows] = useState<AuditRow[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    const load = () =>
      callApi<AuditRow[]>("/api/v1/audit?limit=100", apiKey)
        .then((list) => { if (alive) { setRows(list); setError(""); } })
        .catch((caught: unknown) => { if (alive) setError(caught instanceof ApiError ? caught.message : "Audit unavailable"); });
    void load();
    const handle = setInterval(load, 3000);
    return () => { alive = false; clearInterval(handle); };
  }, [apiKey]);

  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">WORKSPACE / GOVERNANCE</span>
        <h1>Audit Trail</h1>
        <p>Every lease operation and rejection, with the policy version and request ID. Refreshes every three seconds.</p>
      </div>
      {error && <div className="notice" role="alert">{error}</div>}
      <div className="card task-table-wrap">
        <table aria-label="Audit events">
          <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Resource</th><th>Outcome</th><th>Policy</th><th>Request</th></tr></thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td>{formatTime(row.at)}</td>
                <td>{row.actor}</td>
                <td><ShieldCheck size={12} className="teal" /> {row.action}</td>
                <td><code>{row.resource.slice(0, 8)}</code></td>
                <td>{row.outcome}</td>
                <td><code>{row.policy_version}</code></td>
                <td><code>{row.request_id.slice(0, 8)}</code></td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={7} className="empty">No audit events yet.</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}
