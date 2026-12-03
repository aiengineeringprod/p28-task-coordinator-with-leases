import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Clock, KeyRound, RefreshCw, RotateCcw, Send, ShieldAlert } from "lucide-react";
import { ApiError, callApi, newIdempotencyKey } from "./api";
import { buildAcquireBody, buildTaskBody, defaultTaskForm, labelFor, validHolder } from "./logic";
import type { TaskForm } from "./logic";
import type { Lease, Task } from "./types";

interface Held {
  holder: string;
  token: number;
  /** The token before the most recent grant. Sending it on purpose shows the stale-write rejection. */
  previous: number | null;
}

interface LogLine {
  id: number;
  tone: "ok" | "bad" | "info";
  text: string;
}

interface PendingWrite {
  taskId: string;
  body: { holder: string; fencing_token: number; kind: "progress" | "complete"; note: string; drop_response: boolean };
  key: string;
}

let logSeq = 0;

/** Operator console. Every mutation carries the fencing token it was issued with. */
export default function TaskConsole({ apiKey, canWrite }: { apiKey: string; canWrite: boolean }) {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [form, setForm] = useState<TaskForm>(defaultTaskForm);
  const [holder, setHolder] = useState("worker-a");
  const [leaseSeconds, setLeaseSeconds] = useState(4);
  const [note, setNote] = useState("step complete");
  const [dropResponse, setDropResponse] = useState(false);
  const [held, setHeld] = useState<Record<string, Held>>({});
  const [pending, setPending] = useState<PendingWrite | null>(null);
  const [log, setLog] = useState<LogLine[]>([]);
  const [busy, setBusy] = useState(false);

  const current = tasks.find((task) => task.id === selected) ?? null;
  const heldHere = current ? held[current.id] : undefined;

  const say = (tone: LogLine["tone"], text: string) => {
    logSeq += 1;
    setLog((lines) => [{ id: logSeq, tone, text }, ...lines].slice(0, 8));
  };

  const refresh = async () => {
    try {
      const list = await callApi<Task[]>("/api/v1/tasks?limit=20", apiKey);
      setTasks(list);
      setSelected((existing) => existing ?? list[0]?.id ?? null);
    } catch (caught) {
      say("bad", caught instanceof ApiError ? caught.message : "Could not load tasks");
    }
  };

  useEffect(() => {
    void refresh();
    // refresh is stable for a given key; the list reloads when the key changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiKey]);

  /** Runs one action. Errors become log lines with the stable code label. */
  const act = async (label: string, work: () => Promise<void>) => {
    setBusy(true);
    try {
      await work();
      await refresh();
    } catch (caught) {
      if (caught instanceof ApiError) {
        say("bad", `${label}: ${labelFor(caught.code, caught.message)} (${caught.code})`);
      } else {
        say("bad", `${label}: request failed`);
      }
      await refresh();
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    let body;
    try {
      body = buildTaskBody(form);
    } catch (caught) {
      say("bad", caught instanceof Error ? caught.message : "Invalid task");
      return;
    }
    void act("Submit", async () => {
      const task = await callApi<Task>("/api/v1/tasks", apiKey, { method: "POST", body, idempotencyKey: newIdempotencyKey("task") });
      setSelected(task.id);
      say("ok", `Submitted "${task.title}" as pending`);
    });
  };

  const acquire = () => {
    if (!current) return;
    let body;
    try {
      body = buildAcquireBody(holder, leaseSeconds);
    } catch (caught) {
      say("bad", caught instanceof Error ? caught.message : "Invalid holder");
      return;
    }
    const taskId = current.id;
    void act(`Acquire as ${holder}`, async () => {
      const lease = await callApi<Lease>(`/api/v1/tasks/${taskId}/lease`, apiKey, { method: "POST", body });
      setHeld((map) => ({
        ...map,
        [taskId]: { holder: lease.holder, token: lease.fencing_token, previous: map[taskId]?.token ?? null },
      }));
      say("ok", `Granted token ${lease.fencing_token} to ${lease.holder} for ${leaseSeconds}s`);
    });
  };

  const renew = () => {
    if (!current || !heldHere) return;
    const taskId = current.id;
    const { holder: owner, token } = heldHere;
    void act("Renew", async () => {
      const lease = await callApi<Lease>(`/api/v1/tasks/${taskId}/lease/renew`, apiKey, {
        method: "POST",
        body: { holder: owner, fencing_token: token, lease_seconds: leaseSeconds },
      });
      say("ok", `Renewed token ${token}; deadline moved to ${lease.expires_at.slice(11, 19)}`);
    });
  };

  const write = (kind: "progress" | "complete", token: number | undefined) => {
    if (!current) return;
    const owner = heldHere?.holder ?? holder;
    const body = { holder: owner, fencing_token: token ?? heldHere?.token ?? 0, kind, note, drop_response: dropResponse };
    const key = newIdempotencyKey("write");
    void sendWrite(current.id, body, key, kind === "progress" ? `Write (${kind})` : "Complete");
  };

  const sendWrite = (taskId: string, body: PendingWrite["body"], key: string, label: string) =>
    act(label, async () => {
      try {
        await callApi(`/api/v1/tasks/${taskId}/writes`, apiKey, { method: "POST", body, idempotencyKey: key });
        setPending(null);
        say("ok", `${label} accepted with token ${body.fencing_token}`);
      } catch (caught) {
        if (caught instanceof ApiError && caught.code === "UNKNOWN_OUTCOME") {
          setPending({ taskId, body, key });
          say("info", "Response lost after the write was applied. Replay with the same key to learn the result");
          return;
        }
        throw caught;
      }
    });

  const replay = () => {
    if (!pending) return;
    const { taskId, body, key } = pending;
    void sendWrite(taskId, { ...body, drop_response: false }, key, "Replay");
  };

  const staleWrite = () => {
    if (!current || !heldHere || heldHere.previous === null) {
      say("info", "Acquire a second time first: the earlier token becomes stale and can be sent on purpose");
      return;
    }
    const body = { holder: heldHere.holder, fencing_token: heldHere.previous, kind: "progress" as const, note: "late write from the old token", drop_response: false };
    void sendWrite(current.id, body, newIdempotencyKey("stale"), "Stale write (expected to be rejected)");
  };

  const simple = (label: string, path: string, body?: unknown) => {
    if (!current) return;
    const taskId = current.id;
    void act(label, async () => {
      await callApi(`/api/v1/tasks/${taskId}${path}`, apiKey, { method: "POST", body });
      say("ok", `${label} done`);
    });
  };

  const release = () => {
    if (!current || !heldHere) return;
    simple("Release", "/lease/release", { holder: heldHere.holder, fencing_token: heldHere.token });
  };

  const sweep = () => {
    void act("Sweep expired leases", async () => {
      const result = await callApi<{ reclaimed: number }>("/api/v1/leases/sweep", apiKey, { method: "POST" });
      say("ok", `Reclaimed ${result.reclaimed} expired lease(s)`);
    });
  };

  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">WORKSPACE / TASK CONSOLE</span>
        <h1>Task Console</h1>
        <p>Submit work, acquire a lease, renew it, and write with the fencing token. Use the stale-write button after a second acquire to see the rejection.</p>
      </div>
      {!canWrite && <div className="notice" role="note">This key is a viewer. Mutations are disabled; use an operator key to drive the coordinator.</div>}

      <div className="console-grid">
        <form className="card form-grid" onSubmit={submit} aria-label="Submit a task">
          <h2><Send size={16} className="teal" /> Submit a task</h2>
          <label htmlFor="title">Title</label>
          <input id="title" value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} disabled={!canWrite} />
          <label htmlFor="purpose">Purpose</label>
          <input id="purpose" value={form.purpose} onChange={(event) => setForm({ ...form, purpose: event.target.value })} disabled={!canWrite} />
          <div className="field-row">
            <label>Lease seconds<input type="number" min={1} max={120} value={form.lease_seconds} onChange={(event) => setForm({ ...form, lease_seconds: Number(event.target.value) })} disabled={!canWrite} /></label>
            <label>Reclaims<input type="number" min={0} max={5} value={form.max_reclaims} onChange={(event) => setForm({ ...form, max_reclaims: Number(event.target.value) })} disabled={!canWrite} /></label>
          </div>
          <button className="primary" type="submit" disabled={!canWrite || busy}>Submit task</button>
        </form>

        <div className="card form-grid" aria-label="Choose a task">
          <h2><KeyRound size={16} className="teal" /> Task</h2>
          <label htmlFor="task-select">Task</label>
          <select id="task-select" value={selected ?? ""} onChange={(event) => setSelected(event.target.value || null)}>
            {tasks.length === 0 && <option value="">No tasks yet</option>}
            {tasks.map((task) => <option key={task.id} value={task.id}>{task.title} · {task.status}</option>)}
          </select>
          <button className="secondary" onClick={() => void refresh()}><RefreshCw size={14} /> Refresh</button>
          {current && (
            <p className="muted-note">Token {current.fencing_token} · {current.status} · reclaims {current.reclaim_count}/{current.max_reclaims}</p>
          )}
        </div>
      </div>

      <div className="card action-panel" aria-label="Lease actions">
        <h2><Clock size={16} className="teal" /> Holder actions</h2>
        <div className="field-row">
          <label>Holder<input value={holder} onChange={(event) => setHolder(event.target.value)} disabled={!canWrite} aria-invalid={!validHolder(holder)} /></label>
          <label>Lease seconds<input type="number" min={1} max={120} value={leaseSeconds} onChange={(event) => setLeaseSeconds(Number(event.target.value))} disabled={!canWrite} /></label>
          <label>Note<input value={note} onChange={(event) => setNote(event.target.value)} disabled={!canWrite} /></label>
          <label className="check"><input type="checkbox" checked={dropResponse} onChange={(event) => setDropResponse(event.target.checked)} disabled={!canWrite} /> Lose the next response</label>
        </div>
        <div className="action-row">
          <button className="primary" onClick={acquire} disabled={!canWrite || !current || busy}>Acquire</button>
          <button className="secondary" onClick={renew} disabled={!canWrite || !heldHere || busy}>Renew</button>
          <button className="secondary" onClick={() => write("progress", undefined)} disabled={!canWrite || !heldHere || busy}>Write progress</button>
          <button className="secondary" onClick={() => write("complete", undefined)} disabled={!canWrite || !heldHere || busy}>Complete</button>
          <button className="secondary" onClick={release} disabled={!canWrite || !heldHere || busy}>Release</button>
          <button className="secondary" onClick={staleWrite} disabled={!canWrite || !current || busy}><ShieldAlert size={14} /> Stale write</button>
          <button className="secondary" onClick={() => simple("Reclaim", "/lease/reclaim")} disabled={!canWrite || !current || busy}>Reclaim expired</button>
          <button className="secondary" onClick={sweep} disabled={!canWrite || busy}>Sweep expired</button>
          <button className="secondary" onClick={() => simple("Cancel", "/cancel")} disabled={!canWrite || !current || busy}>Cancel task</button>
          {pending && <button className="primary" onClick={replay} disabled={busy}><RotateCcw size={14} /> Replay with same key</button>}
        </div>
      </div>

      <div className="card log-panel" aria-live="polite" aria-label="Action log">
        <h2>Results</h2>
        <ul>
          {log.length === 0 && <li className="muted-note">Actions appear here with the stable error code.</li>}
          {log.map((line) => <li key={line.id} className={`log-${line.tone}`}>{line.text}</li>)}
        </ul>
      </div>
    </section>
  );
}
