export interface Question {
  prompt: string;
  options: [string, string, string];
  correct: 0 | 1 | 2;
  explanation: string;
}

const rawQuizzes: Record<string, Question[]> = {
  "Leases & Expiry": [
    {
      prompt: "A worker stops renewing its lease. When may a second worker acquire the same task?",
      options: ["Only after the lease deadline has passed (or the holder released it)", "As soon as the second worker asks, because leases are advisory", "After the API restarts"],
      correct: 0,
      explanation: "A lease is a time-bound claim. The coordinator refuses LEASE_HELD while the deadline is in the future, so a live holder is never silently displaced.",
    },
    {
      prompt: "Which clock decides whether a lease is expired?",
      options: ["The database clock (clock_timestamp), read under the task lock", "Each worker's local clock, reported in its request", "The browser clock of whoever opened the UI"],
      correct: 0,
      explanation: "Every operation reads the database clock while holding the row lock. Skewed worker clocks cannot extend or shorten another worker's lease.",
    },
    {
      prompt: "Why do renewals use a short, fixed window instead of one long lease?",
      options: ["A crashed holder blocks the task only until its short deadline passes", "Long leases are not allowed by the database", "Renewals make the write path faster"],
      correct: 0,
      explanation: "The window is the bound on how long a dead holder can block work. Renewal keeps a healthy holder's claim alive, and expiry recovers everything else.",
    },
    {
      prompt: "A renewal arrives one millisecond after the deadline. What is the correct outcome?",
      options: ["Refused with LEASE_EXPIRED; the holder must stop and acquire again", "Accepted, because the holder was alive a moment ago", "Accepted, but the token changes"],
      correct: 0,
      explanation: "Expiry is inclusive at the deadline. A late renewal cannot resurrect a lease another worker may already be recovering, so it is refused.",
    },
    {
      prompt: "What does reclaim do to a task whose lease expired?",
      options: ["It spends one unit of the reclaim budget and returns the task to pending", "It deletes the task and its history", "It marks the task completed so nobody repeats it"],
      correct: 0,
      explanation: "Reclaim is a retry. The lease row is closed as reclaimed, the task goes back to pending, and the reclaim counter moves. Past max_reclaims the task fails instead of looping.",
    },
    {
      prompt: "Why is a live lease never reclaimed, even by an operator?",
      options: ["Reclaim checks the deadline under the lock and refuses LEASE_NOT_EXPIRED", "The API has no reclaim endpoint", "Operators can only read tasks"],
      correct: 0,
      explanation: "Taking a live claim away would duplicate work. The rule is deterministic and tested: reclaim applies only to an expired, active lease.",
    },
    {
      prompt: "A holder releases its lease voluntarily. What happens to the token?",
      options: ["The token stays issued; the next acquire issues a higher one", "The token is reset to 1", "The token is reused by the next holder"],
      correct: 0,
      explanation: "Tokens only increase. A released token is stale the moment a newer one is issued, so reuse would let an old writer pass the gate.",
    },
  ],
  "Fencing Tokens": [
    {
      prompt: "What is a fencing token for?",
      options: ["Ordering grants so that a stale holder's writes can be rejected", "Encrypting the request body", "Counting how many times a task was viewed"],
      correct: 0,
      explanation: "The token is monotonic per task. The storage layer accepts writes only from the latest token, so a paused holder cannot overwrite its successor.",
    },
    {
      prompt: "A worker pauses for longer than its lease, then resumes with its old token. What happens?",
      options: ["Its write is rejected with FENCING_TOKEN_STALE and recorded on the timeline", "The write is accepted, because the token was once valid", "The task is failed immediately"],
      correct: 0,
      explanation: "Validity is judged against the latest issued token, not the time the token was granted. The rejection is kept as evidence for reviewers.",
    },
    {
      prompt: "A request presents token 9 when the latest issued token is 3. How should the coordinator treat it?",
      options: ["Refuse it as FENCING_TOKEN_UNKNOWN; it was never issued", "Accept it, because higher numbers are newer", "Renumber the tokens to match"],
      correct: 0,
      explanation: "A token above the counter cannot come from the coordinator. Treating it as unknown defends against forged or copied tokens.",
    },
    {
      prompt: "Why does the holder's identity alone not protect the write?",
      options: ["Identities can be reused after a restart or a bug; the token is the single-use proof of the current grant", "Identities are never checked", "The database cannot store names"],
      correct: 0,
      explanation: "Two processes can share a worker name. The gate checks the token and the holder together, so a same-named stale process is still rejected.",
    },
    {
      prompt: "Where must the fencing check happen to be effective?",
      options: ["At the final write, inside the same transaction that changes the state", "Only in the client library, before the request is sent", "In a cache in front of the database"],
      correct: 0,
      explanation: "A client-side check can be bypassed or race with a grant. Enforcing under the row lock at the storage boundary is what makes the guarantee hold.",
    },
    {
      prompt: "A holder sends a progress write, the response is lost, and it retries. What prevents double application?",
      options: ["The Idempotency-Key stores the first outcome; a replay returns it with 200", "Nothing; the holder must avoid retries", "The database runs the write twice and keeps the last copy"],
      correct: 0,
      explanation: "The fenced write is idempotent per task and key. A replay with the same body returns the stored record, and a different body under the same key is a conflict.",
    },
    {
      prompt: "Which outcome must a client treat as unknown rather than failed?",
      options: ["A write that may have been applied before its response was lost (UNKNOWN_OUTCOME)", "Any 4xx response", "A validation error on the request body"],
      correct: 0,
      explanation: "After a lost response the write may already be committed. The safe move is to replay with the same key, not to assume failure or to send a new key.",
    },
  ],
  "Races & Consistency": [
    {
      prompt: "Eight workers call acquire on the same pending task at once. How many leases should exist afterwards?",
      options: ["Exactly one; the others receive LEASE_HELD", "Eight, one per worker", "Zero, because the race cancels the grant"],
      correct: 0,
      explanation: "Each acquire locks the task row. The first commit grants the lease; the rest see a live lease when they get the lock.",
    },
    {
      prompt: "Why lock the task row instead of retrying an UPDATE with a version check?",
      options: ["The lock makes the decision and its write one atomic step over several tables", "Version checks are not supported by PostgreSQL", "Locks are faster than any other approach"],
      correct: 0,
      explanation: "A grant touches tasks, leases and events. Holding one row lock for the whole decision keeps them consistent without partial states.",
    },
    {
      prompt: "A renewal races an expiry and a reclaim. Which invariant must always hold?",
      options: ["Each renewal in the timeline carries the token that was current at that point", "Renewals always win over expiry", "Renewals never fail"],
      correct: 0,
      explanation: "Serialisation on the row decides the order. The timeline is the proof: every renewed event must match the token current at the time.",
    },
    {
      prompt: "Two concurrent reclaims and two concurrent acquires run after expiry. What must not happen?",
      options: ["Two different holders receive the same fencing token", "One reclaim is refused", "The second acquire returns LEASE_HELD"],
      correct: 0,
      explanation: "Duplicate tokens would make the fence meaningless. The counter increments under the lock, so each grant gets a unique value.",
    },
    {
      prompt: "Six identical writes with the same Idempotency-Key arrive concurrently. What is stored?",
      options: ["One record; the other five are replays of it", "Six records", "No record, because the requests collide"],
      correct: 0,
      explanation: "The unique key per task is checked after the lock. The first commit stores the record; later requests read it and replay.",
    },
    {
      prompt: "A task reaches its reclaim limit during a race. What is the expected end state?",
      options: ["Failed with RECLAIM_LIMIT_REACHED, and no further grant", "Leased to whoever wins the race, forever", "Pending again with an unlimited budget"],
      correct: 0,
      explanation: "The limit is part of the same decision as the reclaim. Exceeding it fails the task, so retries stay bounded even under contention.",
    },
    {
      prompt: "Why does the coordinator use the database clock rather than the request time?",
      options: ["Deadlines must be judged by one clock that all workers share", "The request time is always in UTC", "The database clock is more precise than any other"],
      correct: 0,
      explanation: "Workers on different hosts drift. One authoritative clock makes expiry a property of the data, not of whichever machine asked.",
    },
  ],
  "Operations & Security": [
    {
      prompt: "A viewer key calls the acquire endpoint. What is the correct response?",
      options: ["403 FORBIDDEN_ROLE, decided by the policy gate before any lock", "200, because reads and acquires look similar", "401, because the key is invalid"],
      correct: 0,
      explanation: "The key is valid, so it is not an authentication failure. The role lacks the acquire permission, so the policy denies it by default.",
    },
    {
      prompt: "A request body contains a tenant_id field. How is it handled?",
      options: ["Rejected by the strict schema; tenant identity comes from the API key only", "Used to choose the tenant", "Silently ignored"],
      correct: 0,
      explanation: "Tenant identity from untrusted input is a classic escalation path. The schema forbids extra fields and the key is the only source of identity.",
    },
    {
      prompt: "Another tenant asks for a task ID that exists in this tenant. What does it see?",
      options: ["404 TASK_NOT_FOUND, the same as for a task that does not exist", "The task, read-only", "403, which confirms the task exists"],
      correct: 0,
      explanation: "Returning the same response for missing and foreign tasks avoids confirming that another tenant's identifier is real.",
    },
    {
      prompt: "Which telemetry is safe to export from a lease operation?",
      options: ["Identifiers, fencing tokens, operation names and outcome codes", "Write notes, payload contents and bearer keys", "Full request bodies for debugging"],
      correct: 0,
      explanation: "Spans carry only what an operator needs to correlate and count. Free text and secrets stay out of traces and logs.",
    },
    {
      prompt: "Which metric best shows that fencing is doing its job in production?",
      options: ["Rejected writes with reason FENCING_TOKEN_STALE, alongside lease handoffs", "Average CPU time per request", "Number of tasks created today"],
      correct: 0,
      explanation: "Stale rejections are the evidence that a paused or partitioned holder was stopped. Handoffs show how often ownership actually changed.",
    },
    {
      prompt: "A runbook entry says a task is stuck in leased with an expired deadline. What is the first step?",
      options: ["Run the sweep or the operator reclaim endpoint, then check the timeline", "Edit the database row by hand to pending", "Delete the lease rows"],
      correct: 0,
      explanation: "Reclaim is the supported path and it writes the audit and timeline records. Manual edits bypass fencing and erase the evidence.",
    },
    {
      prompt: "What limits the damage if the coordinator's own dependency stalls?",
      options: ["Bounded lease windows, renewal budgets and reclaim limits", "Unlimited retries until it recovers", "Holding every lock until the dependency returns"],
      correct: 0,
      explanation: "Each limit is explicit and testable. Deadlines stop holders, budgets stop endless renewal, and reclaim limits stop endless retry.",
    },
  ],
};

/** Places the correct option at position (index mod 3) so answers cycle A, B, C instead of always A. */
function spreadAnswers(questions: Question[]): Question[] {
  return questions.map((question, index) => {
    const target = index % 3;
    if (target === question.correct) return question;
    const answer = question.options[question.correct];
    const others = question.options.filter((_, position) => position !== question.correct);
    let next = 0;
    const options = [0, 1, 2].map((position) => (position === target ? answer : others[next++])) as Question["options"];
    return { ...question, options, correct: target as Question["correct"] };
  });
}

export const quizzes: Record<string, Question[]> = Object.fromEntries(
  Object.entries(rawQuizzes).map(([track, questions]) => [track, spreadAnswers(questions)]),
);

export const glossary: [string, string][] = [
  ["Lease", "A time-bound, exclusive claim on one task. It ends at a deadline unless its holder renews it, or it is released or reclaimed earlier."],
  ["Fencing token", "A number issued with every grant. It increases per task, and only the latest value may renew, release or write."],
  ["Holder", "The worker identity that owns the current lease. It must match on every holder action, together with the token."],
  ["Expiry", "The point at which a lease's deadline passes, judged on the database clock. An expired lease can no longer be renewed or written to."],
  ["Reclaim", "Taking back an expired lease and returning the task to pending. Each reclaim spends one unit of the task's reclaim budget."],
  ["Renewal budget", "The maximum number of times a single lease may be extended. It bounds how long a holder can hold work without making progress."],
  ["Stale write", "A write carrying an older token than the latest grant. It is rejected with FENCING_TOKEN_STALE and recorded as evidence."],
  ["Unknown outcome", "A write that may have been applied before its response was lost. The client replays the same Idempotency-Key to learn the result."],
  ["Idempotency key", "A client-chosen key that makes a submission or write safe to repeat. The same key with a different body is a conflict."],
  ["Row lock", "A database lock taken with SELECT FOR UPDATE. It serialises every lease operation on one task, which makes each decision atomic."],
  ["Clock skew", "The difference between clocks on different hosts. Expiry uses one database clock, so skew cannot change a lease's deadline."],
  ["Timeline", "The ordered record of every acquire, renew, release, reclaim, write and rejection for one task. It is the audit trail for ownership."],
  ["Replayable scenario", "A fixture with fixed steps that runs through the real lease operations and gives the same expected codes every time."],
  ["Reclaim limit", "The maximum number of expired leases a task may survive. Past it the task fails rather than cycling forever."],
];

export const tools: [string, string, string][] = [
  ["FastAPI", "Typed HTTP routes, dependency-injected authentication and generated OpenAPI with examples. It serves the lease API and Swagger UI.", "API"],
  ["SQLAlchemy 2 + asyncpg", "Async PostgreSQL access. Every lease decision is explicit SQL under SELECT FOR UPDATE, so the locking is visible in code review.", "Data"],
  ["PostgreSQL 16", "The single source of truth for tasks, leases, fenced writes and the audit trail. Transactions and row locks give the atomicity the coordinator needs.", "Data"],
  ["Pydantic v2", "Strict request and response contracts. Unknown fields are rejected, so tenant identity cannot be smuggled into a body.", "Contracts"],
  ["React 19 + Vite", "The operator console. The lease timeline animates from the timeline API and respects prefers-reduced-motion.", "UI"],
  ["nginx (unprivileged)", "Serves the built UI and proxies /api to the backend. Only the UI port is published to the host.", "Deploy"],
  ["OpenTelemetry", "Spans for each lease operation carry identifiers and outcome codes. Export is enabled only when an OTLP endpoint is configured.", "Observability"],
  ["Prometheus client", "Counters for operations and rejected writes, plus gauges read from PostgreSQL at scrape time.", "Observability"],
  ["pytest + Vitest + Playwright", "Unit, race and API tests on the backend, component tests on the UI, and browser checks for the screenshots.", "Quality"],
];
