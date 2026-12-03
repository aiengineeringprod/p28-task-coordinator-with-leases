# ADR-0002: Use the database clock and a per-task row lock for every lease decision

## Status
Accepted for P28.

## Context
Lease expiry compares a deadline with "now". If each worker supplies its own time, skewed clocks can
extend or shorten another worker's claim. Two concurrent acquires or a renewal racing an expiry must
also produce one consistent outcome.

## Decision
Each lease operation runs in one transaction that starts with `SELECT ... FOR UPDATE` on the task row,
reads `clock_timestamp()` from PostgreSQL, decides with the pure rules in `leases/rules.py`, then writes.
Deadlines are stored as database timestamps. Requests never carry a time.

## Consequences
- Skewed worker clocks cannot change a deadline.
- Concurrent operations on one task are serialised; operations on different tasks do not block each other.
- Tests exercise the races (`test_races.py`): eight concurrent acquires yield one lease; reclaim and
  acquire racing never duplicate a token; six identical writes store one record.
- Each decision is a pure function, so the rules can be read and tested without a database.
