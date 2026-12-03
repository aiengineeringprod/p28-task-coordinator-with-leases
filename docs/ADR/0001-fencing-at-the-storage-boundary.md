# ADR-0001: Enforce fencing tokens at the storage boundary, under the row lock

## Status
Accepted for P28.

## Context
A worker that pauses (garbage collection, a partition, a slow renewal) can resume after its lease has
expired and another worker has taken over. Its writes must not overwrite the new owner's work. Checking
the lease in the client is not enough: the check and the write can race, and a bug can skip the check.

## Decision
Every grant increments a per-task counter. The new value is the holder's fencing token. Renew, release,
complete and progress writes must present the latest token. The check runs in the same transaction that
changes state, under the task row lock. Rejected attempts are committed and shown on the timeline.

## Consequences
- A stale holder is refused with `FENCING_TOKEN_STALE`, and the refusal stays as evidence.
- The guarantee covers the coordinator's own state. A downstream system that the holder calls is not
  protected unless it also checks the token. This is recorded as a residual risk in `security/threat-model.md`.
- The lock serialises operations on one task. That is acceptable at this scale; it is measured in `eval/results.json`.
