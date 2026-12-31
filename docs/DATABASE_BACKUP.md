# Offline database backup and recovery (E18/E19/E31/E37/E40)

Base RC1 #74 5bbdc4a891cfaa56ff8efa887ad447ec49343508: both push/PR
Python jobs green (654 tests); Windows source smoke passed, packaged
verification pending at preflight. Prior #73 full Windows passed.

## Closed local database maintenance only

Acknowledge explicit offline confirmation. Existing trusted absolute local
source directory, existing runtime lock, clean shutdown row; acquire lock
while all cooperating processes are excluded. Known database filenames
only; required events/runtime tables, minimum expected tables per database,
SQLite quick_check(1) and exact halted/shutdown state. Deny unknown database
names, sidecars, symlinks at files, oversized files. 128 MiB/file, 512 MiB
total. Read-only immutable SQLite inspection is only appropriate for these
closed copies. Unknown non-database files are excluded; no claim of a complete
user-directory backup. No source modification beyond opening the existing
lock file, no migration, credentials, network, paid service or new dependency.

Create a distinct new directory with exclusive mkdir and exclusive file
creation. Copy/hash bounded bytes with stable file identity, fsync each file,
rehash originals before releasing runtime lock, write canonical manifest last.
Verify exact inventory, digests, SQLite consistency, schema and runtime state.
Restore only to a distinct new directory, recheck exact backup before/after,
no overwrite or auto-resume. Failed operations attempt cleanup of owned
new files only. The runtime creates a new lock and starts halted. No directory
fsync/power-loss atomicity guarantee. No in-place recovery, malicious
filesystem/ancestor defense, network share detection or cryptographic
authenticity. Backups are NOT encrypted. Use trusted local access-controlled
encrypted storage; do not send database copies to GitHub or third parties.
Original evidence and exported artifact files are not copied; retain separately.
A corrupted/tampered database may still pass quick_check if internally valid;
semantic store validation remains required after startup.

## Commands

Use absolute paths and a closed instance:
- python -m nexus_exchange.database_backup backup <source> <new-backup> --confirm-offline
- python -m nexus_exchange.database_backup verify <backup>
- python -m nexus_exchange.database_backup restore <backup> <new-test-data> --confirm-offline

The [portable recovery launcher](OFFLINE_RESTORE.md) uses the v2 format.
The source CLI continues to support v1. Both verify the complete bounded
Scout observation and checklist history, saved profile and available
search receipt links before declaring success. Older profile revisions are
valid historical contexts. Unknown or corrupted data requires local review.
Never restore over a live data directory. The diagnostic now backs up the
owned synthetic instance after partial settlement, restores to a separate
new directory and opens that restored copy, requiring explicit resume,
then validates historical Council audit, obligation and receipt chain before
final modeled settlement and reserve calculation. No real user files touched.
The preview bundle verifier requires this diagnostic stage.

Nine new regression methods for real local database copying, halt/lock,
confirmation, destination, sidecar, corruption, schema/state and cleanup.
Existing deterministic Genesis test exercises full copied recovery. CI source
and frozen Genesis smoke require the same recovery path. No local test run
claimed. Main gate acceptance unchanged 0/42. Next: dependency/license and
independent security review, native maintenance usability, verified RC build.

## Scout report compatibility and downgrade precautions (review candidate)

The database-only backup does not include engagement-latest.json, even though
new Scout terminal journal events may carry a SHA-256 digest of its report.
Preserve this file separately with the closed instance, along with user evidence
and artifacts; do not advertise the database backup alone as a complete Scout
history snapshot. The latest report can be absent or unconfirmed after an
interrupted publication. Do not synthesize a digest, terminal success or report
from incomplete records. A readable legacy JSON report may exceed the archive
limit after canonical encoding; preserve the original bytes for review rather
than repeatedly retrying or manually truncating it.

Before an upgrade, halt, close and drain the application, verify the existing
backup using the documented source CLI, preserve non-database files in a
separate protected location while the instance remains closed, and record the
exact application build identity. Use a distinct new test directory for any
restore; keep original data and backup untouched. This manual procedure is not
a transactionally verified combined snapshot and has not completed a downgrade
drill. Older builds may reject digest-bearing journal records or newer schemas.
Do not point an older build at upgraded data, strip event fields, edit the journal,
or resume automatically. Only use a verified pre-upgrade backup with its matching
build for rollback; otherwise retain the data and use the compatible newer reader
until a reviewed migration exists. All acceptance and legal/authority safeguards
remain in force. No user data is uploaded or shared.

## Optional combined snapshot v2 (candidate)

Pass `--build-id <exact-lowercase-40-character-git-commit>` to the backup command to opt in to a combined closed-instance snapshot. This is an operator-asserted build identity, not a verified executable signature or downgrade guarantee. The manifest explicitly records whether the latest Scout report exists; when present it is copied byte-for-byte, bounded to 1 MiB, validated by the existing strict report decoder, hashed, and rechecked under the same runtime lock as the databases. Restore verifies actual destination hashes, preserves raw legacy encodings, and never resumes automatically. Invalid reports fail closed without replacing original data. Preserve malformed files separately for review. Existing v1 database-only manifests and commands remain readable and unchanged; v1 does not include the report. User evidence and exports remain excluded. A report digest is local integrity evidence, not source authenticity, verified successful task completion or permission. No directory-level power-loss or adversarial filesystem guarantee. Test a separate restore with the matching build before relying on it. Full native recovery drill and independent review remain outstanding.

## Combined snapshot journal semantics (review candidate)

V2 now also runs the existing bounded event projection on the copied events database during creation, verification and restore. SQLite quick_check and matching file hashes alone cannot detect invalid task-state transitions. Valid interrupted or unconfirmed tasks remain intact; no digest is synthesized, no automatic replay or resume. This does not authenticate history, establish report-to-journal agreement, or validate every other database's application schema. V1 behavior is unchanged. New tests cover invalid transitions in the original and rehashed backup, plus abrupt process exit followed by halted recovery and separate restore. They are written but not locally executed; direct checkout DNS failed. Native recovery and independent acceptance remain outstanding.


## Combined snapshot historical archive validation (review candidate)

V2 also validates every retained cycle_briefs record in the events database,
including the oldest row hidden by the desktop's 29-entry selector. At most
30 records are permitted; validate each bounded report, hash, status, and
timestamp metadata using the same read-only decoder as the desktop. A missing
archive table is valid for legacy data and is not created. A malformed archive
or unexpected schema object rejects combined creation, verification and restore;
preserve the original data for inspection. V1 remains unchanged. This is
local structural/content integrity, not authentication or report-to-journal
agreement. Six focused tests and three existing history tests passed locally
on Python 3.13.5; combined-backup integration test and hosted/native verification
of this increment are pending.


## Combined snapshot advisory integrity (review candidate)

V2 checks the entire bounded advisory-attempt ledger using the same canonical
record decoder as RuntimeGuard, rejecting malformed rows, duplicates, excess
capacity and unexpected ledger triggers. The optional launch marker in the
events database is also checked without initialization or clearing. Legacy
absence of that table remains valid. Valid unresolved reservations and launch
markers are preserved byte-for-byte; this does not establish worker exit,
permit retry, clear quarantine, authorize resume or authenticate history.
V1 behavior is unchanged. Two new integration methods exercise source and
rehashed backup corruption, restore preservation and malformed launch markers.
Local checkout DNS failed; hosted regression and independent review pending.


## Combined snapshot quarantine schema (review candidate)

V2 validates the optional launch-marker table shape (including hidden columns,
primary key and NOT NULL metadata), rejects triggers attached to it even when
empty, and uses the bounded token reader without initialization, repair or
clearing. This is a targeted check, not exhaustive database schema attestation,
authentication or worker-exit evidence. Legacy absence remains valid. V1 is
unchanged. Four focused SQLite tests passed locally; full backup integration
and native verification remain pending.


## Final-entry reparse admission and owner recovery boundary (2026-12-13)

Backup/verify/restore now require the final input directory to be a directory in its own lstat observation, not merely a followed directory, and reject the Windows reparse-point attribute on that directory and on input file observations. Existing missing-directory denial is retained. This catches observed junction-like final entries and regular-looking reparse files; it is not an ancestor, handle-bound, ACL or race-proof containment guarantee. Trusted local storage remains required; native Windows behavior awaits successor CI. Four focused methods passed against reconstructed path helpers on Python 3.13.5 (two failing assertions before correction); real local ordinary and symlink fixtures plus synthetic reparse attributes. No full checkout locally (GitHub DNS failure).

Owner enrollment remains a distinct trust boundary. The offline first-enrollment primitive creates owner-authorization.sqlite3 and owner-passphrase.sqlite3 in an independently OS-protected directory; neither is included in the ordinary backup allowlist. If placed in the ordinary source directory, the existing unknown-database check rejects the backup rather than copying them. Do not copy either into a normal backup, delete them to make backup succeed, or restore an old authority generation to bypass authentication. Separate protected recovery and independent owner provisioning remain required before E36/E40 acceptance. No new authority or recovery override.


## Bounded runtime-state projection (review candidate)

Both snapshot formats project at most two rows from main.runtime_guard_v1, bound text by SQLite byte length (not character length, which can stop at NUL), and project incorrectly typed or oversized values to NULL. The existing single-row, slot and clean-shutdown semantic checks remain mandatory. This limits malformed values crossing into Python, not SQLite's internal work or memory, arbitrary schema processing, malicious database rollback or authentication. Four synthetic in-memory SQLite regression methods passed locally against the extracted query (three failed against the predecessor query); full checkout remains DNS-blocked and successor hosted verification is pending.

## Snapshot connection and required schema checks (review candidate)

Before semantic inspection, enforce and read back trusted_schema, ignore_check_constraints, writable_schema and read_uncommitted OFF and query_only ON. Missing or incompatible PRAGMA results deny inspection rather than silently degrade. Required table membership now uses bounded scalar probes against main.sqlite_master with exact case-sensitive names; unrelated schema names are never transferred to Python. The existing subset policy, quick_check, runtime row validation and journal checks remain intact. This is not exhaustive schema validation, a bound on SQLite internal resource consumption, virtual table admission policy, rollback protection or a replacement for protected owner provisioning. Five local fixture test methods passed using extracted helper code and SQLite 3.46.1 (seven failing assertions/subtests against predecessor behavior). Full checkout DNS blocked; hosted integration and independent review pending.


## Combined opportunity observation validation (E18/E19/E31/E38/E40; review candidate, 2026-12-14)

V2 combined backup, verification and new-directory restore validate every canonical
opportunity observation in the closed archive, rather than only SQLite pages or
the most recent 100 observations visible in the UI. A bounded query-only
transaction checks the capacity before streaming rows, bounds text and payload
bytes before projection, uses the same canonical decoder as historical review,
and rejects duplicate identities. V1 behavior is unchanged. No repair,
deletion, rotation, authority change or reference-coverage assertion. This is
not source authenticity, process-lineage verification, independently verified
backup provenance or a hostile-filesystem guarantee.

Local isolated SQLite control-flow tests: five missing-helper errors before
implementation, five passed after with mocked canonical decoder boundary.
Python 3.10 grammar checked for the isolated helper. Full checkout DNS remains
unavailable; the six new production-path tests (including corruption outside
the recent window and a rehashed backup) require hosted CI. No independent QA.

Predecessor 3512b951a6d677ea374c8e924d5bf6786f57d845 passed Windows
[49380334897](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49380334897),
Python PR [49380334927](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49380334927),
and push [49380322854](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49380322854).
Windows: 3522 collected, 3519 passed, 3 skipped, source security and packaged
smoke steps green. Non-expired unsigned [artifact 16805136922](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49380334897/artifacts/16805136922),
14932419 bytes, GitHub-reported SHA256
28bae2f14f86deda6f16abe2737c4b0e0d4d63789f397f9699fc4458d9981c31;
not independently downloaded in this cycle. CI checkout tree
1100bbe26a7dfafa14ab958c65d97976683c1895 matches exact head tree. No owner-machine
acceptance. Formal gate count 0/42. Frozen candidates unchanged. Next:
verify successor, inventory process-lineage and durable references before
any retention plan, protected enrollment/recovery, independent offline pilot.

Operative #116 and Exchange #2/adaptation/H01-H08 reviewed read-only; no
port. OCDSkit 00ba6871ca329704cb3a747af64763392561a9cf BSD-3-Clause,
Python >=3.11, JSON dependencies not adopted. Vercel Hobby linkage and
healthy Supabase project inspected read-only; no cloud writes. Skills listing
empty; no Coder/TinyFish/Context7/Firecrawl needed for standard-library local
validation. No added spend or authority.


## Combined process lineage validation (E18/E19/E31/E38/E40; review candidate, 2026-12-14)

V2 now verifies recorded process lineage in the same query-only transaction as
canonical observations. It permits legacy absence of the lineage table or
unlinked observations, but rejects an unexpected lineage object, mutation
hooks, malformed or oversized identifiers, inconsistent release-derived
keys, orphan references, duplicate identities, and over-capacity process
scopes. All projected values are byte-bounded; iteration is limited to the
existing observation ceiling plus one. No additional tables, dependencies,
repair, deletion, source authentication, reference completeness, or authority.
V1 remains unchanged. OCDS 1.1.5 [release identifier guidance](https://standard.open-contracting.org/latest/en/schema/identifiers/)
confirms process-scoped release IDs; existing repository identity algorithm
reused, no upstream code imported.

Exact predecessor 08d1d4daf3b32a9fc8cdd3ddf79bf3c1285fb7a6 passed [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49393376451),
[Python PR](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49393376736)
and [push](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49393362601).
Windows logs: 3528 collected, 3525 passed, 3 skipped; source security and four
packaged smoke tests passed. Checkout tree a0a2e22591523e73456cce2680a5155609afe211
matches head. [Unsigned preview artifact 16809314972](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49393376451/artifacts/16809314972),
14933216 bytes, GitHub-reported SHA256
7b1485820b0d2b3781d9fa5b83dac58cbe3629affae43d1005090f58a525a486;
not independently downloaded. No owner-machine or independent acceptance.

Isolated SQLite harness with extracted identity functions and a no-op
predecessor adapter: eight failing assertions before implementation, nine
passing methods after (0.007s), Python 3.10 grammar passed. Six production-path
methods added; full checkout DNS failure prevents local integrated execution.
Hosted successor CI required. Formal gates 0/42. Frozen candidates preserved.
Operative #116 and Exchange #2/adaptation/H01-H08 reviewed, no port; OCDSkit
00ba6871ca329704cb3a747af64763392561a9cf BSD-3-Clause requires Python >=3.11,
not adopted. Vercel Hobby and healthy Supabase Nexus read-only checks; skills
catalogue empty. No new cloud writes, spending or commercial authority.
Next: durable pin/reference inventory, exact-state backup/restore evidence,
protected owner enrollment, independent offline and owner-machine acceptance.

## Explicit historical archive pin inspection (E18/E19/E31/E38/E40; review candidate, 2026-12-14)

A bounded read-only primitive resolves up to 100 supplied exact opportunity
key, retrieval time and canonical payload SHA-256 pins against durable rows.
UTC normalization matches existing archive identity encoding. Missing and
digest-mismatched references are counted separately, duplicates and corrupt
rows fail closed, and TEMP shadow objects are ignored. A superseded
observation can still match its historical pin; the current-scenario
latest-only gate is unchanged. No raw payload is returned. This is not
enumeration of durable references, current eligibility, proof of source truth,
backup authenticity, or removal authority. No caller wiring, retention,
schema, permission, or dependency change. Exported/user-selected files may
contain references outside the application's controlled databases.

Private isolated SQLite harness (stubbed canonical decoder, reconstructed
timestamp boundary): six missing-function errors before implementation, six
passes after (0.003s); Python 3.10 grammar passed for the helper. Five new
integrated test methods require successor CI. Full checkout still fails
GitHub DNS; independent review not available.

Verified exact predecessor e65736a4ac57115a428a6b9c446831bd5c396ee3:
[Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49404982315),
[Python PR](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49404982557),
[push](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49404968641) green.
Windows log: 3534 collected, 3531 passed, 3 skipped; all packaging, source
security and executable smoke steps passed. Checkout tree
5688709401284d6489ff552054198ab72614d65e matches head.
[Unsigned artifact 16815332577](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49404982315/artifacts/16815332577),
14934308 bytes, GitHub-reported SHA256
a720cdd8c180e4d6cc7ddd2a2f416c5c8e826506516ec182b4d8cdf804dc870e;
not independently downloaded. Frozen #121/#122 unchanged and ancestors
(91/17 commits ahead, zero behind respectively). No owner-machine acceptance.

OCDS 1.1.5 release/history guidance (https://standard.open-contracting.org/latest/en/primer/releases_and_records/)
reviewed; pinned OCDSkit 00ba6871ca329704cb3a747af64763392561a9cf BSD-3-Clause,
Python >=3.11 and dependencies reviewed, not adopted. Operative #116 and
Exchange #2/adaptation/H01-H08 inspected read-only; no port. Vercel Hobby
and Supabase Nexus healthy project read-only inspection, no deployment or
database writes. Skills catalogue empty; Coder, TinyFish, Firecrawl and
Context7 not needed for standard-library local archive logic. No new spend,
commercial authority or accepted formal gates (0/42).

Next: successor CI, enumerate and validate controlled reference carriers
and explicitly report unknown/external scope, exact-state backup/restore,
protected enrollment/recovery and independent offline acceptance. No deletion.


## Selected scenario reference inspection (E18/E19/E31/E38/E40; review candidate, 2026-12-14)

Scenario v1–v4 files are explicit external reference carriers, not a complete
durable reference registry. Share the existing strict manifest/identity parser
with a read-only batch inspector accepting at most 32 supplied byte strings,
256 KiB each and 2 MiB total. Normalize timestamps and deduplicate identical
pins; conflicting pins, malformed JSON and changed V3/V4 content fingerprints
fail closed. Count legacy v1 unpinned manifests, exact historical matches,
missing and mismatched pins; never return payloads or authorize removal.
No path discovery or file reads, no current deal evaluation, no UI wiring,
schema migration, new dependency, or write permission. The caller must supply
a query-only transaction and explicit non-halted state. Supplied-reference
matching does not prove domain validity, backup authenticity, global coverage,
or current eligibility. External exports and unknown carriers still block any
retention decision.

Exact predecessor 017acfa8bfb80f086fd103b66faf1740f6eff271 passed
[Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49415289014),
[Python PR](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49415288975)
and [push](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49415278514).
Windows log 3539 collected, 3536 passed, 3 skipped; all source and packaging
steps successful. [Unsigned artifact 16819837820](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49415289014/artifacts/16819837820),
14936725 bytes, GitHub-reported SHA256
51cc70a555f30b7be0bc4b353ef23caeb31713fe41739176b4559b9c07f94023,
expires 2027-03-14. Not independently downloaded or owner-machine tested.
Five isolated helper tests (real SQLite, stubbed parser and archive pin lookup)
failed for absent method then passed (0.005s); Python 3.10 grammar check on
helper passed. Full local checkout still fails DNS; four added integrated
methods and shared parser refactor require hosted successor verification.
Independent QA outstanding; formal gates remain 0/42.
Frozen #121/#122 heads unchanged at inspection. Operative #116 and Exchange
#2/adaptation/H01-H08 read-only review, no port. OCDSkit pinned
00ba6871ca329704cb3a747af64763392561a9cf BSD-3-Clause manifest requires
Python >=3.11 and JSON processing dependencies; not adopted. Vercel Hobby
and healthy Supabase Nexus confirmed read-only, skills catalogue empty.
No new spending, cloud writes or commercial permissions.

Next: verify successor; classify remaining report/bundle/controlled storage
reference carriers, exact-state backup/restore and independent owner
enrollment/lifecycle acceptance. No archival deletion.

## Selected prepared scenario bundle references (E18/E19/E31/E38/E40; review candidate, 2026-12-14)

Extend selected scenario reference inspection to prepared V1 bundles with
embedded V4 manifests and V4 deal reports. Accept at most eight byte strings,
2 MiB each and 4 MiB combined; reuse the strict manifest parser and existing
2 MiB aggregate manifest limit. Bind the report's exact input SHA256, all
three content pins, opportunity key and normalized retrieval timestamp to
the embedded manifest; require explicit false authority flags. Reject
mismatched or malformed bundles and use the existing read-only historical
pin inspection. Report assessments and other report content are NOT
authenticated or recomputed; this is reference-scope consistency only.
No standalone report inspection, filesystem discovery, global coverage,
deletion, backup authenticity, current eligibility, or commercial authority.

Exact predecessor 4289cbd0fc8a16ef7c4de129ad4f237c3b7243fd:
[Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49425059199),
[Python PR](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49425058804),
[push](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49425048389) green.
Windows log: 3543 collected, 3540 passed, 3 skipped; all source and packaged
checks passed. Checkout tree c9b44cb97bfa1e5ac277a70fd83454146eb5f5b9
matches head. [Unsigned artifact 16826518661](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49425059199/artifacts/16826518661),
14938659 bytes, GitHub-reported SHA256
0315e5d5e87b94c09b8c631815f6b05d11df13f39b1bbaea9df7a97be8891560;
expires 2027-03-15 UTC. Not independently downloaded or owner-machine tested.

Private isolated helper: six missing-function errors before implementation,
six passes after (0.001s); Python 3.10 grammar parsed. Real SQLite transaction,
stubbed parser, policy, timestamp and downstream inspector boundaries;
not full application execution. Four added integrated regression methods
require hosted successor verification. GitHub DNS unavailable for local
checkout. Independent QA pending, formal acceptance 0/42. Frozen candidates
unchanged. Exchange #2, Operative #116, H01-H08 and agency adaptation reviewed
read-only; no port. OCDSkit pinned 00ba6871ca329704cb3a747af64763392561a9cf
manifest BSD-3-Clause and Python >=3.11 with dependencies reviewed; no adoption.
Vercel Hobby linked project and healthy Supabase Nexus confirmed; no writes.
Skills catalogue empty; no external API/framework change, Coder/TinyFish/
Context7/Firecrawl not needed. No new spend, dependencies, commercial authority.

Next: successor CI, remaining standalone report/reference carriers and
controlled storage inventory; explicit unknown/external scope remains a
retention blocker. Protected enrollment, exact backup/restore and independent
offline/owner-machine acceptance remain release-critical. No deletion.

## Selected standalone scenario report references (E18/E19/E31/E38/E40; review candidate, 2026-12-14)

Inspect only declared archive pins in explicitly supplied V1–V4 deal reports,
at most 32 byte strings, 256 KiB each and 2 MiB aggregate. Strict JSON and
version-specific top-level schema, normalized timestamps, bounded digest
syntax, explicit offline assessment authority flag and duplicate/conflict
checks precede historical matching in a query-only snapshot. V1 is unpinned.
The original input, embedded observation content and assessment are NOT
authenticated or recomputed; even matched supplied pins do not prove report
integrity, global coverage or removal authority. No file discovery, UI,
schema changes, dependency, deletion, current eligibility or live actions.

Exact predecessor 7d22ead20139da45285329bcbaf4c3b49e2c5a42 passed
[Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49435256825),
[Python PR](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49435256908)
and [push](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49435251371).
Windows log: 3547 collected, 3544 passed, 3 skipped; source security and four
packaged smoke steps passed. Checkout tree d3102e5ded8bc9049ff30afffba04d9572c4062e
matches head. [Unsigned artifact 16831102295](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49435256825/artifacts/16831102295),
14940118 bytes, SHA256 from GitHub metadata and upload log
315bbee5b67b4d2bc133e832568fa314e3f2ec0e16b6f94d88e6037a67e96a84,
expires 2027-03-15 UTC. Download bytes not independently verified.

Private isolated harness failed on absent helper import, then 6/6 tests
passed (0.009s) with SQLite fixtures and stubbed policy, parsing and pin
lookup boundaries; helper Python 3.10 grammar passed. Local git ls-remote
fails DNS, full checkout not available. Four integrated test methods
added, successor CI and independent QA required. Formal acceptance 0/42.
Frozen #121/#122 unchanged at inspection. Agency #2, Operative #116 and
H01-H08 inspected read-only, no port. OCDS 1.1.5 history guidance reviewed
(https://standard.open-contracting.org/latest/en/primer/releases_and_records/);
pinned OCDSkit 00ba6871ca329704cb3a747af64763392561a9cf manifest BSD-3-Clause,
Python >=3.11 and JSON dependencies, no adoption. Vercel Hobby linked
project and healthy Supabase Nexus confirmed; no writes. Skills catalogue
empty; no Coder, TinyFish, Context7 or Firecrawl action required.

Next: successor CI, controlled reference-carrier inventory (unknown/external
scope remains a retention blocker), exact-state backup/restore, protected
owner enrollment and independent offline/owner-machine acceptance.
No additional spending or commercial permissions.

## Mixed scenario reference inventory (E18/E19/E31/E38/E40 review candidate, 2026-12-14)

`inspect_mixed_scenario_references(connection, *, manifests=(), bundles=(), reports=(), halted=None)`
combines explicitly selected scenario manifests, prepared bundles and standalone reports
within one query-only SQLite transaction. Existing per-carrier byte/count limits
are unchanged; total selection is limited to 32 documents and 4 MiB, including
at most eight prepared bundles. Existing public inspector results stay compatible.
Validation and collection are separated from lookup, so normalized exact pins
deduplicate across all three carrier types and conflicting digests for one
historical identity fail before archive lookup. Only bounded counts and fixed
non-authority flags are returned; legacy unpinned documents prevent supplied
reference completeness. No user-directory discovery, authenticity claims,
retention, removal or commercial authority. External/unselected records remain
outside the inventory; neither complete reference coverage nor backup identity
is established.

Predecessor 73843dd: Python push 49443211716, PR 49443216545 and Windows
49443216553 succeeded; 3551 tests run, 3 skipped, 3548 passed, all four packaged
smoke checks successful. Artifact 16835456235 is a non-expired unsigned
portable preview. CI checkout tree 3f81b6d811e8258de9f9622b845188992b78dd55.
Independently downloaded 14940068-byte ZIP: SHA256
134c7456164dde7e2b41cd6e8fe48bfcac014a531647faba9911579fa35b51d8;
ZIP CRC, six members, executable and report SHA256 digests matched.
Full local checkout still unavailable (GitHub DNS resolution). Private
SQLite harness: six new test methods failed for missing mixed API (14
assertions/subtests), original wrapper control passed; after change 7/7 passed
in 0.010s. Exact predecessor inspection block git blob identity
2992bafccc6eab2eb39ede8133df56f295e6a4ff; tested modified block
0ce2bbc374462d63ea10b5405f6866b14c6e7501, Python 3.10 grammar passed.
Manifest parser, Governor and downstream archive lookup were reconstructed/stubbed
in harness; four integrated regression methods added, not executed locally.
Successor hosted CI and independent review required; formal gates 0/42.
Frozen #121/#122 and Operative untouched. No new dependency, deletion,
commercial permission or spend. Next: controlled inventory UI/runbook and
exact-state backup/restore evidence, separately authenticated owner consent
and reference-coverage acceptance before any retention operation.

## Native selected scenario reference inventory (E18/E19/E31/E38/E40 review candidate, 2026-12-14)

Research → Work from a file → **Inspect historical references** opens an explicit
multi-file JSON picker. The local worker classifies the exact selected bytes
as scenario manifests, prepared bundles or standalone reports, uses the
existing strict parsers and checks a single query-only archive transaction.
It reuses the bounded descriptor-based local deliverable reader with a new
2 MiB maximum for explicitly selected JSON. Aggregate cap 32 documents /
4 MiB; existing per-kind caps still apply. Unknown types and duplicate
JSON members reject the batch. Halt is checked before dialog dispatch,
between files, during reads, before archive open and before returning.
The output is the mixed inspector's bounded counts; no filename or raw
content is added to the result. Reports can be exported by the existing
explicit export action. No automatic file discovery, archive creation,
retention or external action. The selected-file reader assumes trusted local
filesystem ancestors and is not network-mount, hostile path or OS attestation.
A cooperative halt cannot interrupt a blocking OS file operation. This
is only a selected historical reference inventory; external/unselected
records remain unknown, and assessment/coverage/removal flags stay false.

Verified predecessor e09fc4a: push 49448480272, PR 49448488023, Windows
49448487813 all successful. Windows 3555 tests, 3 skips, 3552 passed,
four packaged smoke steps; CI checkout tree
6ae31d06739ba96a01253f374f839c6c0a34cf79. Artifact 16836353323
14942463 bytes, independently downloaded SHA256
8d85d8f0cee786f323984fde1f4e796b08f976b05a46ded88beb4952495bab46;
all six archive CRCs and executable/diagnostic/security report digests
matched GitHub build records. Unsigned portable preview only.

Local GitHub DNS resolution still blocked. Private isolated test-first
harness initially failed importing the absent selected-file module; six
focused tests passed after implementation (0.053s), Python 3.10 grammar
passed. Exact new module git blob 6735f8c82348c3c0fc4c599c2297133d4dd4d760.
Existing local descriptor reader and parser/policy excerpts reconstructed;
archive and mixed-inspector boundary stubbed. Four integrated tests and
native GUI halt/resume smoke assertions added but not locally executed.
Successor CI and independent QA required. No new dependency, spend,
archive deletion or authority. Formal acceptance 0/42.
OCDS 1.1.5 release/record guidance reviewed
(https://standard.open-contracting.org/latest/en/primer/releases_and_records/);
OCDSkit pinned 00ba6871ca329704cb3a747af64763392561a9cf pyproject BSD-3-Clause,
Python >=3.11 and multiple JSON dependencies, not adopted. Operative #116
and Exchange #2 read-only; no port. Vercel projects and healthy Supabase
Nexus visible; no writes. Superpowers list returned no matching skills
this cycle. Next: verify successor and owner-machine picker behavior,
exact-state backup/restore and owner authentication/independent acceptance.

### Native picker source-inventory correction (2026-12-14)

Initial native picker commit 929e03b triggered push CI failure
[49451613740](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49451613740)
at release_security source inventory validation; 257 Python application
files exceeded the existing hard maximum of 256. Python 3.13 failed
before unit tests; the 3.10 matrix job was cancelled. Correct by moving
the selected-file entrypoint into existing scenario_import.py, where its
mixed inspector already lives, with a function-local import of the shared
reader to avoid a new eager dependency. Remove the extra module and
update imports and test patch targets; no security bounds, tests or
checks weakened. Isolated relocated helper passed six tests (0.056s);
Python 3.10 grammar passed; exact helper-block git blob identity
aa576945c5e8f5efaea749c082bc679b75976c7a. Full native regression and
independent QA still require successor verification.

## Exact backup manifest selection (E18/E19/E31/E38/E40 review candidate, 2026-12-14)

Record the returned `manifest_sha256` in a separate trusted location at backup
creation, not merely beside the backup. Verify or restore a particular
recorded snapshot with the optional exact pin:

```text
python -m nexus_exchange.database_backup verify BACKUP_DIR --expected-manifest-sha256 RECORDED_DIGEST
python -m nexus_exchange.database_backup restore BACKUP_DIR NEW_RESTORE_DIR --confirm-offline --expected-manifest-sha256 RECORDED_DIGEST
```

Replace RECORDED_DIGEST with exactly 64 lowercase hexadecimal characters.
This is the manifest's canonical payload SHA-256, not the SHA-256 of the
whole BACKUP.json file. Both formats remain compatible. The corresponding
Python keyword is `expected_manifest_sha256` on verify_backup and
restore_backup. An invalid supplied pin fails before path access; a different
but otherwise valid manifest is rejected after bounded canonical metadata
validation, before database checks or restore directory creation. Full byte,
SQLite, state, semantic and drift checks still apply, and restore still
requires explicit offline confirmation. Existing unpinned manual calls
remain supported; automated recovery should supply an independently
recorded pin. No automatic resume, new privilege, deletion, encryption
or authentication follows. A pin supplied by the same untrusted backup
does not establish independent identity. External evidence documents
remain outside the backup scope. Continue the owner-machine recovery drill
and separately authenticated approval review; no claim of complete coverage.

Corrected predecessor 3a0ac25: push 49451777908, PR 49451786177 and Windows
49451786159 all succeeded. Windows logs: 3559 tests, 3 skips, 3556 passes,
four packaged smoke steps. Source inventory check passed without relaxing
256-file bound. Checkout tree 42d60b02fec036dea53e885efe11d2fb5d9c3cfc.
Artifact 16838163970, 14944671 bytes, independently downloaded SHA256
9cb95c4c53e5287f7d3a277e66a4def94ba1d4c8c384a62c7c75ad53b96ff584;
six members CRC and executable/diagnostic/security report digests matched.
Unsigned portable preview; owner-machine installation not established.

Private isolated red/green harness exercised actual verify, restore and CLI
function blocks using real synthetic SQLite files and reconstructed
metadata, file, semantic and path helpers. Before change six methods,
20 missing-keyword/CLI errors (legacy test passed); after change 6/6 passed
(0.176 s), Python 3.10 grammar passed. Original blocks git blob SHA-1
a9a83ef899a35fb5f38f9bf2680615202a51af9c and
340161b3b84615f8e3882f457791cbaf49de744f; tested modified blocks
f6865e0acb41e6872fa066551b20a359d00f8501 and
f1895bad2c143cdb524a232801ff6f20cf2a7c84. Five integrated regression
methods added; local full checkout DNS resolution unavailable, no full
local test or independent QA claimed. Existing source file count retained.
Formal acceptance remains 0/42; successor CI required.
Frozen #121/#122 verified ancestors, unchanged; Operative #116 and
Exchange #2 inspected read-only, no port. OCDSkit pinned
00ba6871ca329704cb3a747af64763392561a9cf license/manifest and combine command
reviewed, BSD-3-Clause but Python >=3.11 and JSON dependency audit required;
no adoption. SQLite backup API documentation reviewed
(https://www.sqlite.org/backup.html); no live backup or new API dependency
introduced, since the existing closed-instance multi-file model is needed.
Vercel Hobby and healthy Supabase project confirmed; no writes. Skills
catalogue empty; no Coder, TinyFish, Firecrawl or external model action.
No additional spend or commercial authority.

## Pre-launch restored-state verification (E18/E19/E31/E38/E40 review candidate, 2026-12-14)

After a successful restore and **before the first application launch**, a separate
read-only check can compare the restored directory to the exact selected backup:

```text
python -m nexus_exchange.database_backup verify-restored BACKUP_DIR RESTORED_DIR --confirm-offline --expected-manifest-sha256 RECORDED_DIGEST
```

Use the separately recorded canonical manifest digest. Both directories must
be trusted, closed, local and distinct (not nested); confirmation and pin are
mandatory. The check verifies the source, exact destination inventory, each
file's bytes and existing format-specific SQLite/semantic checks and shutdown
state, then reverifies source and destination. Missing, extra (including runtime
lock and sidecars), altered files or wrong pins reject. The checker never writes,
cleans up, starts or resumes the application; preserve failed directories for
review. It is not hostile-filesystem isolation, authentication, proof of all
external evidence coverage, or independent acceptance. SQLite immutable read
mode assumes no concurrent modifications (https://www.sqlite.org/uri.html).
The successful result is scoped to the unused restoration at inspection time.

Predecessor 54e8c55: push 49459935557, PR 49459943088, Windows 49459943075
all succeeded; Windows 3564 tests, 3 skipped, 3561 passed, four packaged
smoke checks. Checkout tree d806954e7f4e7ae98e69aeb54881a168bb19a118.
Unsigned artifact 16842493663, 14942505 bytes, independently downloaded
SHA256 7f77c61bd08c58e2644ca80bbd78d97204302376753e11420460435ac5b19560.
Six ZIP members CRC and executable/diagnostic/security report digests matched.
No owner-machine launch or production signing claimed.

Local checkout DNS failed. Private isolated harness ran six tests before
implementation (six expected missing-function errors); then all six passed
(0.046s) with real SQLite files and stand-ins for pinned source verification,
snapshot validation, path and file-stream helpers. Python 3.10 grammar for
the new helper passed; isolated candidate blob e2a984f4935c34bd81b338fe0c0a5ef0c7bb910f.
Five integrated test methods and CLI wiring added, not run locally. Successor
hosted CI and independent QA required; formal gates 0/42.
No new dependency or source file. Frozen PRs #121/#122 and Operative untouched.
Agency adaptation and Operative #116 reviewed read-only; no port. OCDSkit
00ba6871ca329704cb3a747af64763392561a9cf BSD-3-Clause and Python >=3.11
manifest reviewed; no adoption. Vercel Hobby and Supabase Nexus healthy visible;
no deployments or migrations. Current skills catalogue empty. No metered
tools or additional expenditure. Next: independent owner-machine closed-state
recovery and halted first-launch acceptance, owner authentication and lifecycle
pilot; no live actions or automatic archive deletion.

## Packaged synthetic recovery drill (E18/E19/E31/E38/E40 review candidate, 2026-12-14)

An owner can run the same bounded synthetic recovery check using the Windows
preview, without Python, external connections or access to personal databases.
From PowerShell in the extracted preview directory:

```powershell
$p = Start-Process -FilePath .\NexusExchange.exe -ArgumentList '--recovery-self-test' -Wait -PassThru
$p.ExitCode
```

Zero indicates successful fixture backup, pinned restore, exact-state
verification and first launch of the restored fixture halted, with preserved
terminal journal history, no replay and unchanged backup. Nonzero means do
not accept the drill. Source invocation: `python desktop.py --recovery-self-test`.
The single exact switch is required; additional arguments fail. No console
output is required (PyInstaller windowed executable has no standard streams).
Both existing source and frozen GUI smoke commands run this same drill before
GUI startup, preserving the four existing packaged smoke labels. The drill
uses only a new temporary directory, a synthetic event journal and real local
recovery operations; no personal directory selection, network, real database
migration, owner authentication or automatic resume. It is not independent
owner-machine acceptance or proof of recovery of actual owner data.

Predecessor a323883: Python push 49467402205, PR 49467407448 and Windows
49467407530 succeeded; 3569 tests run, 3 skipped, 3566 passed, four packaged
smokes. Checkout tree 0074f71a001a7de4156c299d646a594b2f036802.
Unsigned artifact 16845393636, 14946214 bytes. Independently downloaded ZIP
SHA256 039bca715144b18eeaddd363442ef511ac4e418f2cf12ed9891037bb4bc4f90a;
six member CRCs, executable and three diagnostic/security digests matched.
Full checkout DNS blocked. Local red/green focused orchestration harness:
five expected absent-function errors, then 5/5 passing (0.093s) using real
synthetic SQLite storage and stand-in runtime/backup adapters. Python 3.10
grammar and exact helper git blob e9611fd3baa7b77ef427299d7b8ef934b5694e1f.
Two integrated production-path test methods added, not run locally; source
and packaged successor CI and independent QA pending. No new dependency,
source file, authority or spend. Frozen #121/#122 and Operative untouched.
Operative #116 and agency adaptation reviewed read-only; no port. OCDSkit
00ba6871ca329704cb3a747af64763392561a9cf BSD-3-Clause and Python >=3.11
manifest reviewed, not adopted. Vercel Hobby and Supabase healthy confirmed;
no deployments or migrations. Skills catalogue empty. No metered plugins.
Next: independently run packaged owner-machine drill, separately verify
actual closed-state recovery and protected owner enrollment, then offline
lifecycle and release acceptance. Formal gates remain 0/42.

## Repeat-safe interrupted-task recovery drill (E18/E19/E31/E38/E40 review candidate, 2026-12-14)

Extend the existing packaged recovery diagnostic without changing its invocation.
The closed synthetic source now includes one succeeded, one queued and one running
task (six journal records). A pinned backup and new-directory restore must verify
before startup. First launch must remain halted and append exactly two interrupted
records for the queued/running identities, preserve the entire original prefix,
and never replay work. A second launch must stay halted, advance the runtime
revision by the expected startup/shutdown transitions, reconcile zero tasks,
and leave the eight journal records unchanged. The original backup pin is
rechecked. This is a closed-state fixture, not a power-loss simulation, owner
authentication, or proof of crash-consistent copies of live databases.
SQLite guidance: https://www.sqlite.org/howtocorrupt.html#_backup_or_restore_while_a_transaction_is_active

Predecessor 0b2a8fe: Python push 49476536198, PR 49476541590 and Windows
49476541525 all succeeded; 3571 tests run, 3 skipped, 3568 passed; four packaged
smokes including GUI recovery path. Checkout tree 1cca8e9745297cef29b160e7dee0213efdaa9488.
Unsigned artifact 16849223877 (14948565 bytes), independently downloaded ZIP
SHA256 fe9afb5d3b582d7a6d295ff7a668bf52bb730eca5ce26718bf4d5196b1bb8a34;
six members CRC-clean and executable/security/diagnostic SHA256 values matched CI.
Full local checkout DNS unavailable. Isolated helper harness with real SQLite
fixtures and stand-in runtime and backup adapters: six tests, four expected
failures before change; six passed after (0.249s). Python 3.10 grammar passed,
exact helper blob 8eb5fe2ace9fa6c05460f65e28adb6695bdd9b84.
Two new integrated production-path test methods and updated existing assertion
not executed locally. Successor hosted CI and independent QA pending.
No new source files, dependencies, commercial authority or spending.
Frozen #121/#122 untouched; Operative #116 read-only, no code port.
OCDSkit pinned 00ba6871ca329704cb3a747af64763392561a9cf manifest/license
reviewed (BSD-3-Clause, Python >=3.11), not adopted. Vercel Hobby and active
healthy Nexus Supabase visible; no deployment/migration needed. Skills listing
empty; no metered research/automation or external builder needed.
Next: independent owner-machine packaged recovery, actual owner enrollment
and closed-state restore, offline commercial lifecycle acceptance. Gates 0/42.

## Recovery fail-closed regression expectation correction (E18/E19/E31/E38/E40, 2026-12-14)

Exact predecessor 423d9f6: Windows 49484839026 failed the unit-test step
(3573 collected, 1 error, 3 skipped). Python push 49484833290 and PR
49484839073 also failed; push Python 3.13 failed and 3.10 was cancelled.
The Windows traceback in test_recovery_self_test_detects_unreconciled_tasks
shows RuntimeGuard.__init__ -> recover_council -> _require_idle denying
startup with PermissionError ("active worker must drain before local
maintenance"). This is the intended fail-closed boundary: mocked no-op
recover_interrupted leaves queued/running journal tasks. The test incorrectly
expected the later diagnostic ValueError, which cannot be reached in this
case. Correct the test to require the exact permission denial and two
constructor calls (source plus denied first restore, never a second launch).
Add a separate count-inconsistency test invoking the real journal recovery
but returning an incorrect count only on first restored startup; require
the original specific reconciliation ValueError, real counts [0,2], and
no repeated launch. Preserve existing repeat-recovery test and all
production runtime, recovery, Governor, CI and security guards unchanged.
No broad exception acceptance, no test skipping, and no authority expansion.

Local GitHub DNS failure reconfirmed; full checkout not available. Corrected
and additional test methods parsed with Python 3.10 grammar; this is syntax
verification only. Actual red integration evidence is the predecessor hosted
failure; the corrected tests were not executed locally. Successor hosted
verification required, not claimed. Last successful Windows package remains
0b2a8fe, run 49476541525, artifact 16849223877; independently rehashed existing
14948565-byte ZIP (SHA256 fe9afb5d3b582d7a6d295ff7a668bf52bb730eca5ce26718bf4d5196b1bb8a34),
six CRC-clean members, executable and diagnostic/security digests matched.
No additional spending, dependencies or accepted gates (0/42).
Next: confirm successor integrated Python/Windows CI and packaged recovery;
then owner-machine recovery and protected enrollment before offline lifecycle
acceptance. Frozen release candidates and Operative untouched.
