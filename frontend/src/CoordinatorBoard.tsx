import { useEffect, useState } from "react";
import { Activity, Play } from "lucide-react";
import LeaseTimeline from "./LeaseTimeline";
import { callApi, ApiError } from "./api";
import { labelFor, statusTone } from "./logic";
import type { OperationMetrics, ScenarioRun, ScenarioSummary, Snapshot, Timeline } from "./types";

const POLL_MS = 2000;
const TICK_MS = 100;

export default function CoordinatorBoard({ apiKey, canRun }: { apiKey: string; canRun: boolean }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [metrics, setMetrics] = useState<OperationMetrics | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [fetchedAt, setFetchedAt] = useState(() => Date.now());
  const [now, setNow] = useState(() => Date.now());
  const [error, setError] = useState("");
  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [scenario, setScenario] = useState("");
  const [running, setRunning] = useState(false);
  const [run, setRun] = useState<ScenarioRun | null>(null);

  useEffect(() => {
    callApi<ScenarioSummary[]>("/api/v1/scenarios", apiKey)
      .then((list) => { setScenarios(list); setScenario(list[0]?.name ?? ""); })
      .catch(() => setScenarios([]));
  }, [apiKey]);

  useEffect(() => {
    const handle = setInterval(() => setNow(Date.now()), TICK_MS);
    return () => clearInterval(handle);
  }, []);

  useEffect(() => {
    let alive = true;
    const poll = async () => {
      try {
        const [snap, met] = await Promise.all([
          callApi<Snapshot>("/api/v1/coordinator/snapshot", apiKey),
          callApi<OperationMetrics>("/api/v1/coordinator/metrics", apiKey),
        ]);
        const id = selected ?? snap.tasks[0]?.id ?? null;
        const tl = id ? await callApi<Timeline>(`/api/v1/tasks/${id}/timeline`, apiKey) : null;
        if (!alive) return;
        setSnapshot(snap);
        setMetrics(met);
        setTimeline(tl);
        setFetchedAt(Date.now());
        setError("");
      } catch (caught) {
        if (alive) setError(caught instanceof ApiError ? caught.message : "Could not reach the API");
      }
    };
    void poll();
    const handle = setInterval(poll, POLL_MS);
    return () => { alive = false; clearInterval(handle); };
  }, [apiKey, selected]);

  const runScenario = async () => {
    if (!scenario) return;
    setRunning(true);
    setError("");
    try {
      const result = await callApi<ScenarioRun>(`/api/v1/scenarios/${scenario}/run`, apiKey, { method: "POST" });
      setRun(result);
      setSelected(result.task_id);
      setTimeline(result.timeline);
      setFetchedAt(Date.now());
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Scenario failed");
    } finally {
      setRunning(false);
    }
  };

  const counts = snapshot?.counts_by_status ?? {};
  const tiles: [string, number | string][] = [
    ["Live leases", snapshot?.active_leases ?? 0],
    ["Pending", counts.pending ?? 0],
    ["Completed", counts.completed ?? 0],
    ["Rejected writes (10 min)", snapshot?.rejected_writes_recent ?? 0],
    ["Lease handoffs", metrics?.lease_handoffs ?? 0],
    ["Rejected writes (hour)", metrics?.rejected_writes_total ?? 0],
  ];

  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">WORKSPACE / COORDINATOR</span>
        <h1>Coordinator Board</h1>
        <p>Live leases on this tenant's tasks. The countdown is corrected to the server clock, and rejected stale writes stay visible.</p>
      </div>
      {error && <div className="notice" role="alert">{error}</div>}
      <div className="metric-grid" aria-label="Coordinator metrics">
        {tiles.map(([label, value]) => (
          <div className="metric card" key={label}><small>{label}</small><strong>{value}</strong></div>
        ))}
      </div>

      {canRun && (
        <div className="card scenario-bar">
          <Activity className="teal" />
          <label htmlFor="scenario">Replayable scenario</label>
          <select id="scenario" value={scenario} onChange={(event) => setScenario(event.target.value)}>
            {scenarios.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
          </select>
          <button className="primary" onClick={runScenario} disabled={running || !scenario}>
            <Play size={14} /> {running ? "Running (about 3 seconds)" : "Run scenario"}
          </button>
          {run && (
            <table className="scenario-steps" aria-label="Scenario steps">
              <thead><tr><th>#</th><th>Step</th><th>Holder</th><th>Outcome</th><th>Code</th></tr></thead>
              <tbody>
                {run.steps.map((step) => (
                  <tr key={step.index}>
                    <td>{step.index + 1}</td>
                    <td>{step.op}</td>
                    <td>{step.holder ?? "-"}</td>
                    <td><span className={`status-pill status-${step.outcome === "ok" ? "ok" : "bad"}`}>{step.outcome}</span></td>
                    <td>{step.code ? labelFor(step.code, step.code) : "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      <div className="board-grid">
        <div className="card task-table-wrap">
          <table aria-label="Tasks">
            <thead><tr><th>Task</th><th>Status</th><th>Token</th><th>Holder</th></tr></thead>
            <tbody>
              {(snapshot?.tasks ?? []).map((task) => (
                <tr
                  key={task.id}
                  className={`task-row ${selected === task.id || (!selected && timeline?.task.id === task.id) ? "selected-row" : ""}`}
                  onClick={() => setSelected(task.id)}
                >
                  <td><button className="link-button" onClick={() => setSelected(task.id)}>{task.title}</button></td>
                  <td><span className={`status-pill tone-${statusTone(task.status)}`}>{task.status}</span></td>
                  <td>{task.fencing_token}</td>
                  <td>{task.holder ?? "-"}</td>
                </tr>
              ))}
              {snapshot && snapshot.tasks.length === 0 && (
                <tr><td colSpan={4} className="empty">No tasks yet. Submit one from the Task Console.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <div>
          {timeline ? (
            <LeaseTimeline timeline={timeline} fetchedAt={fetchedAt} now={now} />
          ) : (
            <div className="card empty">Select a task to see its lease timeline.</div>
          )}
        </div>
      </div>
    </section>
  );
}
