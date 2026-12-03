import { ArrowRight, BookOpen, CheckCircle2, Code2, Layers, ShieldCheck } from "lucide-react";
import { glossary, tools } from "./knowledge-data";

export const sourceModules = [
  "contracts", "rules", "common", "acquire", "renew", "release", "reclaim", "fenced_write",
  "service", "policy", "scenarios", "store", "main",
] as const;

const moduleCaptions: Record<string, string> = {
  contracts: "Strict Pydantic contracts. Unknown fields are rejected and tenant identity never comes from a body.",
  rules: "The pure lease and fencing decisions. No I/O, so every rule has a unit test.",
  common: "Shared transaction helpers: the task row lock, the database clock, event and audit records.",
  acquire: "Grants a lease and issues the next fencing token. Reclaims an expired lease first, in the same transaction.",
  renew: "Extends the current holder's lease. Renewal and expiry race on the row lock; the first commit wins.",
  release: "The holder gives the task back. Same gate as a write: latest token, live lease, matching holder.",
  reclaim: "Takes back an expired lease and spends the reclaim budget. A live lease is never reclaimed.",
  fenced_write: "The only way a holder changes state. Accepted and rejected writes are both recorded, and keys are idempotent.",
  service: "Idempotent submission, cancellation and the facade that turns a committed rejection into an error response.",
  policy: "Deny-by-default role gate and the submission checks. The policy version is written to every audit row.",
  scenarios: "Runs the replayable fixtures through the real lease operations, with bounded sleeps.",
  store: "Tenant-scoped read models: the timeline, the snapshot and the operation metrics.",
  main: "FastAPI routes, the error envelope, authentication wiring and the operations endpoints.",
};

export function Architecture() {
  const steps = [
    ["01", "Acquire", "Lock the task, grant, issue token"],
    ["02", "Renew", "Extend while the token is current"],
    ["03", "Write", "Fenced gate under the same lock"],
    ["04", "Expire", "Database clock decides the deadline"],
    ["05", "Reclaim", "Spend budget, requeue or fail"],
  ];
  return (
    <div className="architecture" aria-label="Lease flow from acquire through renew, fenced write, expiry and reclaim">
      {steps.map(([number, title, caption], index) => (
        <div className="arch-pair" key={number}>
          <div className={`arch-node node-${index}`}><span>{number}</span><strong>{title}</strong><small>{caption}</small></div>
          {index < steps.length - 1 && <ArrowRight className="flow-arrow" size={18} />}
        </div>
      ))}
    </div>
  );
}

export function LeaseCycle() {
  const stages = ["Acquire", "Renew", "Write", "Expire"];
  return (
    <figure className="lease-cycle card" aria-label="Lease cycle: acquire, renew while live, write with the token, then expire and reclaim">
      <svg viewBox="0 0 760 180" role="img" aria-labelledby="lease-title">
        <title id="lease-title">A lease is acquired, renewed while live, used for fenced writes, then expires and is reclaimed</title>
        <path className="flow-track" d="M90 90 H670" />
        <circle className="lease-token" r="9" cx="90" cy="90">
          <animate attributeName="cx" values="90;670" dur="6s" repeatCount="indefinite" />
        </circle>
        {stages.map((label, index) => {
          const x = 90 + index * 193;
          return (
            <g key={label}>
              <rect x={x - 66} y={62} width={132} height={48} rx={10} className={index === 3 ? "node-back" : "node-step"} />
              <text x={x} y={91} textAnchor="middle" className="svg-label">{label}</text>
            </g>
          );
        })}
        <path className="flow-return" d="M670 120 C670 170 90 170 90 120" />
        <text x={380} y={170} textAnchor="middle" className="svg-caption">an expired lease is reclaimed; it is never silently taken over</text>
      </svg>
      <figcaption>Each grant carries a new token. The token moves with the lease, and every holder action must present the latest one.</figcaption>
    </figure>
  );
}

export function FencingGate() {
  return (
    <figure className="fencing-gate card" aria-label="Fencing gate: a stale token is rejected, the current token is accepted">
      <svg viewBox="0 0 760 210" role="img" aria-labelledby="gate-title">
        <title id="gate-title">Two writes reach the gate. The one with the old token is rejected, the one with the current token is accepted</title>
        <rect x={300} y={40} width={160} height={120} rx={14} className="node-step" />
        <text x={380} y={92} textAnchor="middle" className="svg-label">Fence gate</text>
        <text x={380} y={116} textAnchor="middle" className="svg-caption">latest token = 2</text>
        <g className="gate-stale">
          <rect x={20} y={28} width={180} height={44} rx={10} className="reject-chip" />
          <text x={110} y={55} textAnchor="middle" className="svg-label">write, token 1</text>
          <path className="flow-pulse-red" d="M200 50 H300" />
          <text x={250} y={20} textAnchor="middle" className="svg-caption">stale</text>
          <text x={520} y={58} textAnchor="start" className="svg-label reject-text">FENCING_TOKEN_STALE</text>
        </g>
        <g className="gate-current">
          <rect x={20} y={128} width={180} height={44} rx={10} className="accept-chip" />
          <text x={110} y={155} textAnchor="middle" className="svg-label">write, token 2</text>
          <path className="flow-pulse" d="M200 150 H300" />
          <text x={520} y={158} textAnchor="start" className="svg-label accept-text">accepted and recorded</text>
        </g>
        <path className="flow-track" d="M460 150 H500" />
      </svg>
      <figcaption>The gate compares against the latest token, not the token a holder remembers. Rejections stay on the timeline as evidence.</figcaption>
    </figure>
  );
}

export function RetryFlow() {
  const steps = ["Expired?", "Budget left?", "Requeue", "Acquire", "Limit hit: fail"];
  return (
    <figure className="retry-flow card" aria-label="Reclaim decision loop">
      <svg viewBox="0 0 760 170" role="img" aria-labelledby="retry-title">
        <title id="retry-title">Check expiry, spend reclaim budget, then requeue for a new grant or fail at the limit</title>
        <path className="flow-track" d="M70 85 H690" />
        <path className="flow-pulse" d="M70 85 H690" />
        {steps.map((label, index) => {
          const x = 70 + index * 155;
          return (
            <g key={label}>
              <rect x={x - 58} y={62} width={116} height={46} rx={10} className={index === 4 ? "node-back" : "node-step"} />
              <text x={x} y={90} textAnchor="middle" className="svg-label">{label}</text>
            </g>
          );
        })}
        <path className="flow-return" d="M690 118 C690 160 70 160 70 118" />
        <text x={380} y={156} textAnchor="middle" className="svg-caption">a live lease is never reclaimed; an expired one spends the budget once per reclaim</text>
      </svg>
      <figcaption>Reclaim is a bounded retry. When the budget runs out the task fails with RECLAIM_LIMIT_REACHED instead of cycling.</figcaption>
    </figure>
  );
}

export function Glossary({ items }: { items: [string, string][] }) {
  return (
    <div className="glossary-grid">
      {items.map(([term, definition], index) => (
        <article className="card" key={term}>
          <span className="term-number">{String(index + 1).padStart(2, "0")}</span>
          <h2>{term}</h2>
          <p>{definition}</p>
        </article>
      ))}
    </div>
  );
}

export default function Knowledge({ page, module, setModule, source }: {
  page: string; module: string; setModule: (module: string) => void; source: string;
}) {
  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">KNOWLEDGE BASE / P28</span>
        <h1>{page}</h1>
        <p>How a coordinator grants exclusive, time-bound work, and why a stale holder can never write over its successor.</p>
      </div>
      {page === "About this Project" && (
        <>
          <article className="hero knowledge-hero">
            <div>
              <span className="pill">CHAPTER 19 / COORDINATION</span>
              <h2>Leases expire.<br />Tokens never go back.<br />Stale writers are refused.</h2>
              <p>Submit a task, acquire a lease, renew it, and write with the fencing token. Pause a holder past its deadline, let another worker take over, and watch the old token get rejected on the timeline.</p>
            </div>
            <ShieldCheck size={100} strokeWidth={1} />
          </article>
          <Architecture />
          <LeaseCycle />
          <FencingGate />
          <RetryFlow />
          <div className="knowledge-grid">
            <article className="card"><BookOpen className="teal" /><h2>Exclusivity by lock, not by hope</h2>
              <p>Each operation locks the task row, reads the database clock, decides, and writes in one transaction. Eight concurrent acquires yield one lease.</p></article>
            <article className="card"><Layers className="teal" /><h2>Fencing protects the storage</h2>
              <p>A lease that expired while the holder slept cannot be used to write. The token is checked at the storage boundary, under the same lock as the change.</p></article>
            <article className="card"><ShieldCheck className="teal" /><h2>Rejections are evidence</h2>
              <p>A stale or late write returns 409 with a stable code and is recorded on the timeline. Reviewers see who tried, with which token, and why it was refused.</p></article>
            <article className="card"><CheckCircle2 className="teal" /><h2>Retries are bounded</h2>
              <p>Renewal budgets stop endless holding, and reclaim limits stop endless recovery. Both are data on the task, so they are visible and testable.</p></article>
          </div>
        </>
      )}
      {page === "Code Explained" && (
        <>
          <div className="card code-intro">
            <Code2 className="teal" />
            <div>
              <h2>Read the code that is actually running</h2>
              <p>These are allowlisted modules, read from the API container. Configuration, keys and environment files are never exposed.</p>
            </div>
          </div>
          <div className="tabs" role="tablist" aria-label="Source modules">
            {sourceModules.map((name) => (
              <button key={name} className={module === name ? "selected" : ""} onClick={() => setModule(name)}>{name}.py</button>
            ))}
          </div>
          <div className="code-caption">{moduleCaptions[module]}</div>
          <pre className="source-code"><code>{source || "Connect to the API to load source."}</code></pre>
        </>
      )}
      {page === "Tools & Frameworks" && (
        <div className="tools-grid">
          {tools.map(([name, description, tag]) => (
            <article className="card tool-card" key={name}>
              <span className="tag">{tag}</span>
              <Layers size={24} className="teal" />
              <h2>{name}</h2>
              <p>{description}</p>
            </article>
          ))}
        </div>
      )}
      {page === "Term Glossary" && <Glossary items={glossary} />}
    </section>
  );
}
