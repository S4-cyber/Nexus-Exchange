# Durable local advisory attempts

The new advisory ledger is a standalone candidate for the future private
worker, not a live execution path. See [local advisory contract](LOCAL_ADVISORY_CONTRACT.md).

## Lifecycle and invariants

Reserve a current trusted Council snapshot under its stable saved plan ID,
after explicit consent and Governor permission. Each transaction chooses the
next attempt number, constructs the exact advisory request and commits an
immutable reservation before any future worker could be invoked. There is no
caller-controlled retry number, and refreshing a snapshot or changing a model
does not create a new budget for the same plan. Two cooperating connections
cannot reserve the same outstanding attempt.

Complete only with the same ticket, exact request, current trusted snapshot
and validated bounded response after the worker has drained. The persisted
review is digest-only. Reviewed is terminal and does not authorize execution.
Failure records retain only fixed reason codes; the third failure/interruption
escalates. Invalid completion leaves the reservation open for explicit
maintenance rather than silently retrying. A later reservation is impossible
until the previous one is closed; old tickets cannot complete a later one.

Halted recovery requires exclusive ownership and confirmed worker drain.
RuntimeGuard now performs bounded batch reconciliation under its existing
exclusive directory lock and owner-thread idle/halt checks. Startup remains
halted; same-session outstanding reservations block resume until explicit
maintenance. The desktop has a separate recovery control. No worker exists
yet; future worker integration must prove process death and exclude active
supervisors before allowing this recovery. No running worker, timer,
network, model, replay, commercial authority or durable approval grant.

The store is intended for a trusted cooperating local directory. SHA-256
and schema checks detect accidental corruption or mismatch, not a malicious
local owner who can rewrite the database and digests. The 10,000-plan bound
and 8 KiB record cap are fail-closed; no deletion or rollover is implemented.
Closed-instance database backup now includes the optional ledger; restoration
retains reserved attempts, which the halted runtime reconciles without replay.
Backup remains unencrypted and subject to existing access controls.

## Verification

Seven focused SQLite tests pass locally using mocked advisory boundaries.
Three additional integration tests exercise the actual Council contract,
expired completion, escalation and closed backup/restore. Hosted checks
and independent review remain necessary. No new runtime dependency.


## Runtime-owned advisory recovery — 2026-11-25

- E15/E16/E17/E18/E19/E31/E37/E38/E40, H03/H06/H07: bounded all-plan advisory ledger reconciliation in one transaction, preserving completed states and consuming interrupted reservations; third interruption escalates. Corruption, future timestamps, capacity or a later write failure abort the batch. RuntimeGuard acquires its existing directory lock, starts halted, reconciles optional advisory ledger, reports counts, refuses resume while reservations remain, and requires halted owner-thread idle recovery. Missing ledger is not created. Desktop Settings exposes the separate recovery control and owned GUI smoke tests halt/recovery/resume using an actual saved Council snapshot; no model or dispatch.
- Three focused batch tests failed locally on the absent methods, then all ten isolated ledger tests passed in Python 3.13. Exact local ledger/test Git blob IDs matched. Five actual RuntimeGuard integration tests and native GUI smoke submitted for hosted verification. Full checkout DNS resolution failed; full local regression not performed. This is a cooperating local ownership boundary; future worker integration must prove process death and exclude its supervisor before recovery. Separate event, Council and advisory database recovery operations are not a distributed transaction. Independent review outstanding.
- Exact parent #106 eafabd9680b29b3dbb4bdd844c9eeef7239c5640: both Python 3.10 and 3.13 passed 853 tests (45676932177); Windows 45676932072 passed, artifact 15052078485. Separate UI PR #107 is based on RC3; preserve it and reconcile desktop edits during consolidation. No formal main acceptance (0/42), dependencies, model calls, provider calls, live commercial actions, paid resources or Operative changes.
- Next: fixed synthetic worker contract, actual child cleanup/timeout/death/halt, owner-thread supervision, exact scope revalidation independent of inspection timestamp, then approved runtime/model benchmarking.


## Fresh advisory completion scope — 2026-11-25

- E15/E16/E17/E18/E19/E31/E37/E38/E40, H03/H06/H07: new explicit `complete_current` ledger path reconstructs the exact original request and validates a second trusted Council snapshot after reservation. It compares all stable scope fields, with absolute modeled collection instant rather than relative countdown, and permits the clock-dependent snapshot/schedule digests to change only when the evaluation instant changes. Source hold, evidence IDs, criteria, scenario and plan identity changes fail closed. Drift leaves the reservation open. Legacy exact-original completion is retained for historical fixture compatibility, not fresh dispatch.
- Local TDD: expected absent-module and absent-method red; 16 isolated comparison and SQLite tests pass using actual advisory ledger/clock logic and mocked review boundaries. Three Council-schema integration tests are queued for hosted verification. Exact source/test blob hashes match local. Full checkout unavailable; no full local regression claim. Parent #108 at 5dcf6450aaa7d3c93dfe4e46839e5d2daeb5848b passed the Python 3.10/3.13 hosted checks; Windows preview 45680762786 still running at inspection. Preserve its build and the separate synthetic-worker branch.
- Trust boundary: fresh snapshots must actually be produced by the idle owner-thread ScenarioCouncil after the child has drained. Digest comparison cannot authenticate that caller, and the new method does not yet wire dispatch/re-inspection or provide OS sandboxing. No model, network, commercial action, spend or Operative changes. Formal main acceptance 0/42. Next: consolidate synthetic child supervision with the new owner-side exact scope completion; test re-inspection against real saved scenarios and process death, then separately review model/runtime dependencies.

## Main-table and mutation-trigger boundary (2026-12-01)

The advisory ledger requires its exact main table and rejects any TEMP
table/view with the same case-insensitive name. Reads and writes explicitly
qualify the main schema; plan lookups and updates use binary equality.
Mutating transactions reject unexpected main or TEMP ledger triggers
after acquiring the transaction, immediately before a row write, and
before commit. Offline snapshot validation also rejects those triggers.
Diagnostic reads may inspect the main table while an unexpected trigger
exists, but no attempt may be reserved, completed, failed or recovered
through that schema. The guard reads only bounded presence indicators,
not untrusted DDL text, and preserves transaction ownership and rollback.
No automatic repair, deletion, retry reset, dispatch or permission change.
This is a defense for a trusted cooperating connection; a hostile local
administrator, replaced database or arbitrary in-process code is outside
the security boundary. Independent release review remains outstanding.

## Batch rollback fixture and trigger refusal regression (2026-12-01)

A deliberate unexpected ledger trigger is now refused at transaction entry,
rather than being allowed to fail on a later update. The batch recovery test
therefore uses a separate test-only unique constraint to raise a real
SQLite integrity error after two actual ledger writes. It verifies exact
row and digest rollback, unchanged pending reservations and a subsequent
explicit recovery without consuming more attempts. A separate test exercises
both main and TEMP ledger triggers and asserts that neither the ledger
write method nor the trigger side effect executes. The guard remains intact;
no runtime error suppression, automatic repair, automatic retry, or new
commercial permissions. Hosted full regression must pass before acceptance.

## Relational isolation of advisory ledger (2026-12-01)

The shared write/snapshot schema guard now rejects main-schema foreign-key
declarations into or out of the ledger, including self-references and
case-variant targets. This applies even if enforcement is currently disabled:
a later connection can enable it, and cascading operations can affect other
tables without a user trigger. Unrelated relations and TEMP relations that
cannot reference main tables are not blocked. Diagnostic reads retain their
existing behavior; writes and offline snapshot acceptance reject such schemas.
The guard does not decode DDL or change transaction ownership. No automatic
repair, retry reset, recovery clearance or new authority. Four new and five
existing focused SQLite guard tests passed locally; full hosted and independent
verification remain required.

## Conflict-policy isolation (2026-12-01)

Explicit INSERT OR ABORT and UPDATE OR ABORT override schema-level conflict
policies. An unexpected unique constraint configured with REPLACE must not
silently delete another plan while successfully writing the selected plan.
A constraint violation now propagates to the existing owner transaction for
rollback. The existing bounded record readback, trigger and foreign-key
refusal remain unchanged. No automatic repair, schema migration, retry
reset, recovery clearance or authority is added. The synthetic fixtures do
not establish support for modified schemas. Local SQL tests reproduced the
replacement defect and passed after the change; three actual store-level
regressions await hosted verification.

## Advisory ledger durability admission (2026-12-01)

The disk-backed attempt ledger requires FULL or EXTRA synchronous settings
and a persistent DELETE, TRUNCATE, PERSIST or WAL journal before initialization
and within every owner write transaction, including immediately before row
mutation and commit. Unsafe settings deny reservation, failure recording,
completion and interrupted recovery rather than silently accepting a less
durable retry budget. Read-only diagnostic transactions and offline snapshot
validation retain their previous contract; the check does not change journal
mode, reset attempts, authorize recovery or repair data. The pathless MEMORY
exception is for nondurable SQLite fixtures only. This is configuration
admission, not a guarantee of power-loss durability, process-tree cleanup
or malicious database-writer containment. Five focused SQLite tests passed
locally; three store-level tests and full hosted verification are pending.
