import { ShieldAlert, Timer } from "lucide-react";
import { formatTime } from "./format";
import { formatCountdown, labelFor, leaseFraction, rejectedWrites, remainingMs, riskTone, segmentsFrom } from "./logic";
import type { Timeline } from "./types";

export interface LeaseTimelineProps {
  timeline: Timeline;
  /** Browser time (ms) when the timeline was fetched. Used with server_time to correct the countdown. */
  fetchedAt: number;
  /** Current browser time (ms). The parent ticks this so the countdown animates. */
  now: number;
}

/** Animated lease lanes: one bar per grant, a countdown bar for the live lease, and rejected writes. */
export default function LeaseTimeline({ timeline, fetchedAt, now }: LeaseTimelineProps) {
  const { task, events, writes } = timeline;
  const live = task.status === "leased" && task.lease_expires_at !== null;
  const remaining = live && task.lease_expires_at ? remainingMs(task.lease_expires_at, timeline.server_time, fetchedAt, now) : 0;
  const isLive = live && remaining > 0;
  const fraction = leaseFraction(remaining, task.lease_seconds);
  const segments = segmentsFrom(events);
  const rejected = rejectedWrites(writes);
  const count = Math.max(events.length, 1);
  const indexOf = (id: number) => Math.max(0, events.findIndex((event) => event.id === id));

  return (
    <section className="lease-timeline card" aria-label={`Lease timeline for ${task.title}`}>
      <header className="lt-head">
        <div className="lt-title">
          <span className="eyebrow">LEASE TIMELINE</span>
          <h2>{task.title}</h2>
          <p className="muted-note">Status: {task.status} · reclaims {task.reclaim_count}/{task.max_reclaims} · renewals {task.renew_count}/{task.max_renewals}</p>
        </div>
        <div className="token-badge" aria-label={`Fencing token ${task.fencing_token}`} data-testid="fencing-token">
          <ShieldAlert size={14} /> token {task.fencing_token}
        </div>
        <div className={`countdown tone-${isLive ? riskTone(fraction) : "muted"}`} data-testid="countdown">
          <Timer size={14} />
          <strong>{isLive ? formatCountdown(remaining) : task.status === "leased" ? "expired" : task.status}</strong>
          <small>{task.holder ? `holder ${task.holder}` : "no holder"}</small>
        </div>
      </header>

      <div className="lt-lane" role="list" aria-label="Lease segments, one per grant">
        {segments.length === 0 && <p className="muted-note">No lease has been granted yet.</p>}
        {segments.map((segment) => {
          const start = indexOf(segment.startId);
          const end = segment.endId === null ? events.length : indexOf(segment.endId);
          const left = (start / count) * 100;
          const width = Math.max(6, ((end - start) / count) * 100);
          const active = segment.endId === null && isLive;
          return (
            <div
              role="listitem"
              key={`${segment.token}-${segment.startId}`}
              className={`lt-seg ${active ? "lt-live" : "lt-closed"}`}
              style={{ left: `${left}%`, width: `${width}%` }}
              aria-label={`${segment.holder} held token ${segment.token}, ${segment.endedBy ?? "still live"}`}
            >
              <span>{segment.holder} · token {segment.token}</span>
              <small>{segment.endedBy ?? "live"}</small>
            </div>
          );
        })}
      </div>

      <div className="lt-bar" aria-label="Remaining lease window">
        <div className={`lt-fill tone-fill-${isLive ? riskTone(fraction) : "muted"}`} style={{ width: `${(isLive ? fraction : 0) * 100}%` }} />
      </div>

      <ol className="lt-events" aria-label="Lease events in order">
        {events.slice(-12).map((event) => (
          <li key={event.id} className={`lt-event outcome-${event.outcome}`}>
            <span className="lt-op">{event.operation}</span>
            <span>{event.holder ?? "-"}</span>
            <span>{event.fencing_token !== null ? `token ${event.fencing_token}` : ""}</span>
            <span className="lt-outcome">{event.outcome}{event.reason ? ` · ${labelFor(event.reason, event.reason)}` : ""}</span>
            <time dateTime={event.at}>{formatTime(event.at)}</time>
          </li>
        ))}
      </ol>

      {rejected.length > 0 && (
        <div className="rejected-list" role="list" aria-label="Rejected writes">
          {rejected.map((write) => (
            <div role="listitem" key={write.id} className="reject-row">
              <ShieldAlert size={14} />
              <strong>{labelFor(write.reason, write.reason)}</strong>
              <span>holder {write.holder} sent token {write.fencing_token}</span>
              <span className="muted-note">{write.note}</span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
