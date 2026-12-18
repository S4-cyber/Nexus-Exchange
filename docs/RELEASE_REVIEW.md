# Consolidated offline release review — RC1 candidate

Status: draft, not accepted on main; no production or live commercial authorization.
Base: Genesis PR #73 cac45627635648b5a16611b448eb9d11c2ebf73a
(tree c900b03956cda992925c964201a09c433f22575a); push/PR Python CI
45563193732 and 45563212282 passed 647 tests. Its Windows run
45563212309 was still in progress at preflight. Prior #72 Windows run
45562803758 passed. Main pinned 261a3343de17b537594a333133b9ad118442e6cc.
Base compare: 245 commits ahead, zero behind, 204 changed files. This
candidate targets main directly; it does not merge, close or rewrite earlier PRs.

## Consolidation decisions

- Retain the integrated baseline #21 and the subsequent reviewed stack
  through #73, including the three identical correspondence files from #60.
  Original PRs remain available for independent review and recovery.
- #43 criterion review is incorporated via the later Council coordinator
  stack; current implementation supersedes the earlier candidate. #23's
  standalone offline SAM parser is not included: #24 and subsequent canonical
  SAM connector/archive implement overlapping parsing with a different data
  contract. Do not maintain two incompatible production parsers. A future
  user-selected offline SAM import should reuse the current strict parser.
- Preserve baseline #21's earlier exclusion of disconnected ReviewStore and
  its tests; no user database deletion/migration. This is a review decision,
  not a claim that every historical branch was mechanically merged.
- No paid services, dependencies in the application runtime, provider account
  or Nexus Operative changes. Windows packager remains pinned at PyInstaller
  6.12.0; full transitive build dependency and license review outstanding.

## Candidate gate evidence (not acceptance)

These are scoped evidence indicators from the current integrated source and
observed base CI. "Supported" means relevant local implementation/tests
exist; "Partial" means a material part of the gate remains unfulfilled;
"Blocked" means the required deliverable or external review is unavailable.
They do not change binary acceptance on main. No gate is formally accepted.

| Gate | Candidate evidence | Required remaining review |
|---|---|---|
| E01 | Supported: pinned reuse inventory, SCOUT_FOUNDATION / AGENT_ENGINEERING_ADOPTION | Independent inventory review |
| E02 | Partial: upstream license/manifest notes | Full reuse, runtime/build dependency, distribution license audit |
| E03 | Supported: unittest command and source smoke | Reproduce clean checkout locally |
| E04 | Supported: hosted 3.10/3.13 push/PR CI | Main-targeting exact candidate CI |
| E05 | Supported: strict Scout and source schemas | Independent malformed-input review |
| E06 | Supported: source URL/time and observation digests | Live provenance and attribution audit |
| E07 | Supported: exact identities, archive and duplicate tests | Cross-provider identity reconciliation |
| E08 | Supported: deadline checks, exact USD and FX reference | FX settlement/currency boundary review |
| E09 | Supported: owned procurement fixtures | Fixture coverage review |
| E10 | Partial: bounded consented SAM/TED/UK/Canada adapters | Authorized live sample and provider conformance |
| E11 | Partial: request/page bounds, selected throttles | Provider quotas, continuation, retries and distributed limits |
| E12 | Supported: source failure/stale holds | Real provider failure and current-record compilation |
| E13 | Supported: deterministic Council and ranking | Independent criteria review and calibration |
| E14 | Supported: missing evidence/reason codes | Validate actual facts, not reference counts |
| E15 | Supported: durable bounded attempts, escalation | Independent restart and contention review |
| E16 | Supported: default-deny Governor | Whole-call-site authority audit |
| E17 | Supported: local lock, halt/restart/worker tests | Recovery drill on packaged user environment |
| E18 | Supported: durable SQLite history, scenarios and ledgers | Retention and backup/recovery review |
| E19 | Partial: local integrity and isolation tests | Schema migrations, tenant/access isolation and recovery |
| E20 | Supported: declared Atlas profiles | Authenticated buyer/supplier identity and secure profiles |
| E21 | Partial: declared matching, SEC metadata, capability hints | Independently qualified counterparties and requirements |
| E22 | Supported: modeled costs, probabilities, schedule and returns | Independent commercial assumptions and calculation review |
| E23 | Blocked: catalog/research only | Property adapter, data rights and licensing |
| E24 | Supported: local RFQ drafts | Approved template/content review |
| E25 | Partial: declared recipient evidence and local thread | Persistent correspondence and verified recipient/consent |
| E26 | Partial: bounded supervised owned fixture, not browser | Actual browser containment, egress, origin and process isolation |
| E27 | Partial: bounded CSV/evidence checks | General document extraction, untrusted-content security |
| E28 | Partial: local deliverable obligations | Actual contract templates and independent terms review |
| E29 | Blocked: no signature sandbox | Signature and legal authority verification |
| E30 | Supported: simulated invoice and synthetic receipt reconciliation | Independent financial QA; no real receivables |
| E31 | Supported: idempotency, halt, restart and ledger checks | Interrupted cross-store workflow and backup drill |
| E32 | Supported: owned Genesis diagnostic, 647-test base CI | Exact candidate source/frozen smoke, independent review |
| E33 | Supported: native Scout Matrix | Usability and accessibility review |
| E34 | Supported: native Council and activity views | Owner review and UX/accessibility |
| E35 | Supported: hypothetical receivables, aging and reserve model | No actual balances; independent model review |
| E36 | Blocked: trusted single-user local owner boundary | Authentication, roles and secure credentials |
| E37 | Partial: bounded parsers, negative controls and local hashes | Independent secret, dependency, SBOM and security scan |
| E38 | Partial: failure injections and 647-test base suite | Performance/load benchmarks and adversarial review |
| E39 | Partial: Windows preview and source/frozen smoke | Exact candidate CI/artifact and release environment review |
| E40 | Partial: unsigned portable bundle and recovery tests | Signed installer, repeatable build and real backup/recovery drill |
| E41 | Blocked: commercial/legal review not completed | Independent counsel, data/license and commercial authorization |
| E42 | Blocked: draft only | Accepted gates, independent release review and signed promotion |

Formal main release acceptance remains 0/42; do not turn this table into
a percentage of production readiness. Main merge is a distinct owner/reviewer
decision after verification. E32 is a tested synthetic lifecycle, not revenue.

## Portable Windows preview verification

Use the exact successful Windows workflow linked on the candidate PR.
The workflow checks actual checkout commit and tree (a PR checkout may be
a GitHub synthetic merge commit), then runs all source and packaged smoke
commands. Only after those commands succeed does it generate the manifest
and rerun the isolated source Genesis diagnostic for the report. The
bundle contains NexusExchange.exe, SHA256.txt, GENESIS.json and PREVIEW.json.
Metadata lists completed smoke command names as CI context, not signed
attestations or a cryptographic proof that tests ran.

1. Download the artifact from that run, extract to a new local folder.
2. Compare the hash, not just the filename. PowerShell:
   `(Get-FileHash .\NexusExchange.exe -Algorithm SHA256).Hash` and
   `Get-Content .\SHA256.txt`. Case-insensitive hexadecimal comparison.
3. Inspect PREVIEW.json. Match run ID/attempt and actual checkout commit/tree
   against the workflow log; compare the executable hash. The source diagnostic
   is wholly synthetic. For source users, run
   `python -m nexus_exchange.preview_bundle verify <extracted-directory> --commit <actual-checkout-sha> --tree <checkout-tree-sha> --run-id <run-id>`
   using this candidate's source checkout. The verifier independently checks
   the bundle bytes, canonical metadata, build pins and expected synthetic
   results. No network or user data access. A malicious publisher can
   regenerate hashes; they do not establish authenticity. Do not bypass
   Windows security warnings or install an untrusted executable.
4. Test only in a controlled local preview environment. Do not enter real
   customer data, bank information, payment references or API secrets for a
   release smoke. The source `python desktop.py --genesis-self-test` and
   packaged `NexusExchange.exe --genesis-self-test` exercise a fresh temporary
   directory and discard synthetic working data.

## Recovery / promotion

Use Emergency Halt, let supervised workers drain, then close the app. Do
not copy SQLite files while the app is writing; back up the complete closed
local data directory to an access-controlled location. Restore only into
a separate test environment with compatible schema and verified binary;
startup is halted and requires explicit resume. Verify historical reports
and receipt heads before further testing. No automatic replay or migration
is authorized. A real backup/restore drill, retention policy, installer
signing and independent review remain release blockers. Do not delete
production files or close the historical branches as part of this draft.

Seven new bundle consistency tests; no new application runtime dependency.
Hosted exact-head CI and packaged smoke must be inspected before claims.
No local checkout run claimed.


## Database backup and recovery drill candidate

Use the source CLI `python -m nexus_exchange.database_backup backup <closed-data-dir> <new-backup-dir> --confirm-offline`, `verify <backup-dir>`, then `restore <backup-dir> <new-test-dir> --confirm-offline` with absolute local paths. This is database-only; manually retain original evidence and exported deliverables separately. The implementation requires a clean shutdown and acquires the existing cooperating runtime lock, denies sidecars and unknown database-like names, validates SQLite integrity and known table presence, hashes/copies bounded files, verifies the exact manifest, never overwrites, and restores only into a new directory. Backups are NOT encrypted; store them on access-controlled encrypted storage. No live instance, production restore, user data transfer or automatic resume. A malicious local process or rewritten manifest can defeat local consistency checks. The owned Genesis diagnostic now reopens a restored copy and verifies Council, obligation and receipt history before modeled settlement. This is supporting E18/E19/E31/E37/E40 evidence, not independent acceptance. See docs/DATABASE_BACKUP.md.


## Security inventory candidate

See [SECURITY_INVENTORY.md](SECURITY_INVENTORY.md). The preview workflow now uses an isolated Windows build environment and the exact seven build-package versions observed in successful RC1 CI (including previously installed packaging), verifies dependencies with pip check and emits bounded installed-build and source-tripwire reports. This is not a complete frozen-binary SBOM, hash-locked dependency supply chain, vulnerability scan, history secret scan or license clearance. E02/E37 remain partial; independent security review is still required.

## Consolidation refresh — 2026-11-25

Latest verified ancestor: #88 `a67cbcefe26561c4080e74c4033c33f88d855ce1`, 260 commits ahead of main `261a3343de17b537594a333133b9ad118442e6cc`, zero behind (229 changed paths from compare at preflight). Both Python jobs passed in [45610843466](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/45610843466); 721 tests observed in 3.13 log. [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/45610843456) passed with artifact 15020365877. New consolidated draft includes the local follow-up export increment; earlier review stack and #74 preserved for review. No gate promoted on this evidence alone: E25 remains partial (recipient control/consent unverified), E26/E36/E37/E38/E40/E41 require remaining review. Exact consolidated candidate CI and independent acceptance still required. No external actions or new dependencies. Formal main acceptance 0/42.

## RC2 complete diagnostic and build-pin verification (2026-11-25)
- Exact predecessor `8004193d28071b172489f7e6508e70d32e93efbd` passed Python 3.10/3.13 ([45635505020](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/45635505020), 772 tests) and [Windows source/frozen/Genesis](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/45635525043) (772 tests in Windows log; artifact 15032887793, actual PR checkout fedb13cf0f77af8b9478fabb295fb5edc06fb186).
- H07/H08, E25/E31/E32/E37/E38/E39/E40: preview verification now requires all 37 ordered owned diagnostic checks, including correspondence scope/replay/recovery, all 15 identity digests, exactly one simulated correspondence event, a bounded positive restored database count, and distinct thread/head identities. CI explicitly pins attempt and event in addition to commit/tree/run. Optional CLI flags `--attempt 1 --event pull_request` permit independent comparison against the CI log. Three additional negative-control test methods. Older artifacts remain evidence of their own revision, not current acceptance.
- Local full checkout DNS failed; local red/green not executed. Coherent atomic code/tests/docs submission; exact new CI pending. No external authority, signatures, authentication, paid resources, new dependencies, or formal main acceptance (0/42).


## RC3 consolidation and exact receipt native acceptance — 2026-11-25

Predecessor #94 `ed5903a66bfaefa7627bcb04029f3d0bb55957cc`:
[Python CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/45652000536)
passed 806 tests on both Python 3.10 and 3.13, including all five exact
receipt regression methods. Its [Windows CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/45652000623)
passed source unit, source GUI, source fixture-process, source Genesis and
source security steps; packaging was in progress when this increment was
prepared. The earlier #93 Windows artifact 15041705807 is fully verified
for that revision only. The RC2 main-targeting draft #89 and stacked Scout
review branches remain available for independent review.

E06/E12/E18/E31/E33/E38/E39/E40, H03/H06/H07:
the owned desktop smoke now creates a receipt referencing the already
archived synthetic observation with the exact reviewed SAM query, checks
no duplicate observation is inserted, exercises the native historical
receipt review controller and rejects an out-of-range selection. The
nonblocking synthetic selector exists only in the smoke invocation;
normal UI uses the numbered owner dialog. Receipt/history controls occupy
a separate row. Source and frozen GUI smoke must pass for the consolidated
candidate. No provider calls, new dependencies, live authority or
financial commitments. Full local checkout failed with GitHub DNS
resolution; local red/green and independent QA not performed. No formal
main acceptance (0/42).


## RC3 security evidence binding — 2026-11-25

Verified #95 predecessor e2abf03adb7127c3da46595fd745ecb12b2ec33b:
both Python 3.10 and 3.13 logs report 806 tests OK
(45652532839); full Windows source, native receipt GUI, fixture process,
Genesis, security and frozen executable verification succeeded (45652532806,
artifact 15041332928). Development checks authorized by owner; independent
release approval is separate.

E02/E37/E38/E39/E40, H06/H07: bind both existing security review reports to
a v2 preview manifest by exact file SHA-256, byte count and internal report
digest. Strict canonical bounded schemas, pinned distributions, no findings,
false authority flags. Existing v1 bundles remain verifiable as legacy
only. CI explicitly requires v2 with --require-security-reports on write
and verify; v1 cannot meet that policy. No signature, independent
attestation, full SBOM, advisory/license clearance or authentication.
Five isolated helper tests passed locally after expected missing-module
failure (matching blob hashes); four integration tests added; exact full
checkout DNS blocked and hosted candidate checks pending. No new runtime
dependencies, external actions, cost, Operative changes or formal main
acceptance (0/42).


## Audit the downloaded archive before extraction (candidate, 2026-12-12)

From the reviewed source checkout, run:

```text
python -m tools.preview_zip_audit <downloaded.zip> --zip-sha256 <artifact-metadata-sha256> --manifest-sha256 <manifest-payload-sha256-from-CI-log>
```

Obtain the two pins independently from the exact successful GitHub workflow and artifact metadata; do not trust pins supplied solely by the archive. A passing receipt covers ZIP/member bytes, exact layout, report bindings and manifest consistency. It never extracts or executes the executable and does not replace the existing strict-directory semantic verifier, OS security review, signature verification or owner recovery drill. Use a trusted local directory; observational file identity checks are not race-proof. The verified example for head 9ad725b37fc72e460e55fa54e67c66e4af194f52 is artifact 16651466094, run 49054648754, archive pin 2135bc7ccd392dde194961fd456f1f989e56a64fee29e91f97b56b0fe44a11d8, manifest pin 02af496af80689cf74b756c91484908e55d79f3eb47e247183af6d6060c914be. It is an unsigned development preview, not an accepted release.

## 2026-12-12 — archive audit Windows compatibility (E37/E38/E39/E40; H06/H07)

At exact predecessor 60ad61dbebc4b40b1f8f09f93d26c97bb2283bf4, Python push and PR CI succeeded (49060186973, 49060192350); Windows run 49060192352 failed before packaging: 3328 tests, 7 failures, 1 error, 3 skips. The archive auditor compared path stat and CRT descriptor stat as if IDs and timestamp precision were interchangeable. Native Windows handle identity is now queried with GetFileInformationByHandle and FileIdInfo, using the supported CPython identity width, rejecting unavailable IDs, directories and reparse attributes. Size and native identity bind path to handle; full same-source path and handle observations must remain stable. POSIX retains its original full cross-source comparison. All original tests/assertions remain.

Locally reconstructed exact predecessor blobs; three new tests initially errored on missing helpers, then all 12 focused tests passed on Python 3.13.5 (0.026 s), grammar checked for 3.10. Actual prior successful artifact 16651466094 (run 49054648754) reaudited: all six members verified, ZIP 2135bc7ccd392dde194961fd456f1f989e56a64fee29e91f97b56b0fe44a11d8; executable 9eee56904393f6ae7af3a8647e46effcd7e04e12df2cc4eb61ce2ec2d7e77406. No native Windows execution locally; full checkout DNS failed. Native API compatibility and full successor CI pending. This is observational integrity, not race-proof filesystem containment or publisher authentication. Formal acceptance 0/42. No new dependencies, paid services, live authority or Operative changes. Next: green native regression, protected activation/recovery and effective ACL enforcement, atomic Governor admission, consolidated independent review and owner installation/recovery.


### 2026-12-12 — exact-byte archive verification update

Native Windows archive identity regression restored on [f6736e6](https://github.com/S4-cyber/Nexus-Exchange/commit/f6736e684a163cb638882bf6a7ffccb8c756a630); Windows run [49064849446](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49064849446) passed 3328 tests with 3 skips. [Artifact 16655407463](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49064849446/artifacts/16655407463) independently audited against ZIP and manifest pins recorded in ROADMAP.md; all six members verified. The successor auditor parses a bounded in-memory copy of the exact hashed archive bytes, avoiding a second read from the live file; prior metadata rechecks still apply. This requires up to the existing 128 MiB archive budget plus parser overhead. No extraction or execution, no signature or release authority. Revalidate the exact package on the owner machine; do not substitute this receipt for trusted publisher verification, installation/restore drill or independent approval. The new code passed 14 focused local tests; successor full CI not yet observed.

### Exact checkout scope (optional, recommended for release review)

In addition to the archive and manifest SHA-256 pins, supply all five independently obtained CI identifiers: `--expected-tree`, `--expected-run-id`, `--expected-run-attempt`, `--expected-checkout-commit`, and `--expected-event` (for example `pull_request`). Obtain the checkout commit from the CI job, not merely the PR head; compare its tree against the reviewed head independently. The receipt field `exact_checkout_pins_checked` is true only when all five pins match and the expected packaged smoke declarations are present. It does not prove smoke execution, publisher authenticity, independent security review, or release acceptance. Existing no-scope and three-pin invocations continue to work.

## 2026-12-16 | Owner provisioning and Windows archive verification

The [review head e9f5dbd](https://github.com/S4-cyber/Nexus-Exchange/commit/e9f5dbd5570b01449deb216d82e33e05be9eb83d)
and its PR checkout `5eeaa89275b00208cda309cd8d74265772687499` share tree
`85f2a2d6a02ec68d928f0e37dbaf84ec7ea94e59`. The matching-default-owner
fixture passed on an owner-reported Windows run. The mismatched-owner fixture
passed on [hosted Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49874977267).
Each environment skipped the other case. These results cover the original
temporary-file fixture only. Hosted Windows passed 3,669 tests with 4 skipped.
[Python 3.10 and 3.13](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49874976521)
each passed 3,574 tests with 99 skipped.

### E19, E31, E36, E38 | Disabled first enrollment

The private offline coordinator prepares a fresh 32-byte salt and records the
identity of an empty precreated file and its parents. It uses the existing
passphrase policy and scrypt derivation, writes the initial disabled rows in
one transaction and checks those rows on a fresh read-only connection. Both
opens must match the original file observation. A failed write or confirmation
can leave a complete disabled record. Do not retry or remove the file.
An independently authenticated coordinator must preserve the original plan
privately before writing and use the original subject, salt, independently
rederived verifier and `_expected_pin=plan.pin` for separate read-only review.

The plan holds no passphrase or verifier. It cannot establish identity or
authorize an action. Dedicated protected storage and exclusive access are
caller prerequisites. Durable plan retention across crashes, trusted OS
provisioning, activation, runtime integration, and authenticated Governor
admission remain outstanding. The existing runtime stores are unchanged.

### E37, E38, E40 | Verify a recovery preview before extraction

The standalone verifier previously rejected current v3 bundles. It now
checks the declared smoke sequence for each supported version even when
optional checkout pins are omitted. Pass `--require-recovery-smoke` for
current Windows builds. This requires the v3 recovery step between the
fixture process check and Genesis. A valid v2 archive can still be audited
without that flag. Check actual execution separately in the workflow log.

The corrected verifier checked all six members of the
[unsigned e9f5dbd archive](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49874977267/artifacts/17036276855)
using the following independently obtained pins. Run this example only for
that artifact, from the updated source checkout.

```powershell
python -m tools.preview_zip_audit .\NexusExchange-Windows-x64-preview.zip `
  --zip-sha256 b0b42ce8d6ae3a774fac945360b18d825282510b30020846150d305200adf802 `
  --manifest-sha256 af3152b00c5233287810119e9d14e6ec05d71c1f3f44e7ae064d2d0be358b0f7 `
  --expected-tree 85f2a2d6a02ec68d928f0e37dbaf84ec7ea94e59 `
  --expected-run-id 49874977267 --expected-run-attempt 1 `
  --expected-checkout-commit 5eeaa89275b00208cda309cd8d74265772687499 `
  --expected-event pull_request --require-recovery-smoke
```

Verified executable SHA-256 was
`54193b86ba97a71011b17af7eed5e4b283fa3f6bf61b162aaf9352107c50425d`.
The audit ran without extraction or execution. The earlier artifact predates
the new provisioning coordinator. Local Python 3.13 ran 131 focused tests
with 127 passing and 4 native Windows skips using a source subset verified
against Git blob IDs. Full successor CI and positive native passphrase
provisioning still require separate evidence. Formal release acceptance
remains 0 of 42, pending independent review and owner install and recovery.

## 2026-12-16 | Interrupted enrollment review (E19, E31, E36, E38, E40)

### Evidence for 04f1529

On [04f1529](https://github.com/S4-cyber/Nexus-Exchange/commit/04f1529c985edefc6a4fd1ae4476fe5a75c42113),
the owner reported that both matching-owner fixtures passed in a detached
Windows checkout, including passphrase provisioning. The two mismatched
cases skipped there and passed in the [Windows build](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49877878527).
All four outcomes were therefore observed across two environments. The
fixtures use temporary storage. They do not enroll a real owner.

Windows passed 3,681 tests with five skips. [Python 3.10 and 3.13](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49877878607)
each passed 3,585 with 101 skips. The downloaded [unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49877878527/artifacts/17037382541)
passed the six-member ZIP audit and strict v3 bundle verification. Its ZIP
SHA-256 was `d083b4f0acd3ccb5c431ef338a7bbcc3e0f1ca8a6ed6e1024d6d28ea0b26bb0c`.
These results predate the new checkpoint path.

### Trusted offline recovery candidate

- A separately authenticated coordinator with exclusive access may prepare a
  disabled enrollment in a dedicated protected directory. The database must
  already exist and be empty. The checkpoint path must be unused.
- The coordinator exclusively creates `owner-atomic.plan.dpapi`, protects
  the salt and a binding to the subject and observed files through the existing
  Windows vault primitive, flushes and syncs the file, closes it and verifies
  it before writing SQLite. The checkpoint contains no passphrase or verifier.
- If the operation ends without confirmation, preserve the original database
  and checkpoint. A separate review reads both files without initializing,
  repairing, re-enrolling or enabling the owner. Use the same Windows identity,
  independently established subject and original directory spelling. Changed
  file identities or a different interpreter representation of those identities
  can prevent recovery. Do not regenerate missing records or silently retry.
- Review confirms only the exact initial disabled state. A partial file,
  unavailable protection, or inconclusive observation requires manual review.
  File observations and sync calls cannot prove uninterrupted protection,
  power-loss durability or resistance to privileged rollback.

The new coordinator is private and has no desktop login or Governor activation
path. The Windows restart test exercises actual DPAPI and SQLite in separate
processes with simulated ACL observations. The native checkpoint fixtures
exercise actual Windows permission checks on temporary storage. Report their
results separately. Formal acceptance remains 0 of 42.


## 2026-12-16 — recoverable enrollment checkpoint precommit observation (E19/E31/E36/E37/E38)

Predecessor `0607c3cf461ed133dc8838d44bc99821ce0920c9`: [Windows CI 49890724187](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49890724187) completed 3,699 tests, 6 skips; actual DPAPI fresh-process recovery with simulated ACLs and native incompatible-owner checkpoint denial passed. Compatible-owner checkpoint fixture skipped; owner-side positive checkpoint remains outstanding. Both Python workflows passed. Artifact 17042298354 metadata ZIP digest `82c2d87c6c1ccabd77da2bc3bd169ed7e65cd9dff136347522e008ce74c06ded`; downloaded-byte verification of this successor is outstanding. CI checkout comparison returned zero changed paths. Frozen #123 is 30 commits behind this predecessor, 42 paths changed.

This candidate threads the original ciphertext and protected record identity through the private recoverable provisioning path and checks them immediately before SQLite COMMIT, after native journal observation. Failure rolls back the owned transaction, leaving the checkpoint untouched by application recovery; no retry, authority, activation or credentials exported. Three new integration regression methods inject damage, disappearance and identical-byte replacement during final native observation. Private reconstructed transaction probe (real SQLite/files, modeled identities) reproduced three expected failures without the guard; all four tests passed with the guard including unchanged positive case; Python 3.10 grammar checked for probe. Full local checkout blocked by DNS; repository tests and independent native positive review pending hosted verification. Sequential observations are not continuous locking or privileged rollback resistance. Accepted gates remain 0/42; no new dependencies or external execution. Next: owner-machine checkpoint recovery fixture and authenticated Governor/stop integration after review.

## 2026-12-16 — exclusive owner-storage layout review (E16/E19/E31/E36/E37/E38; H06/H07)

Exact predecessor c4eaae62a4bad9cc8b016012db789b38e41c191b: Windows [49905432825](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49905432825), Python PR [49905432803](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49905432803) and Python push [49905420936](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49905420936) all succeeded. Windows collected 3702 tests, 3696 passed / 6 skipped. All three checkpoint rollback regressions passed; native mismatched-owner checkpoint fixture passed and matching-owner checkpoint fixture skipped. All five packaged diagnostics succeeded. Checkout 676eb73a60c78e61d20cf9208440c3a5d0cde6eb tree 5b9e6c8c4dd1224d83f57ef35ec3c69b9076ecc9 compared with intended head: zero changed paths. [Unsigned v3 preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49905432825/artifacts/17049603719), ZIP digest bf14c76a047150da9431811a569fcfa9d8dab5ce07deef5b3385364e36b209ec (GitHub metadata and upload log), executable digest 63a98373c195a02d0bee87b289048e5fc70de1ce59ab71261903bcd3897b9993 (hosted manifest). Independent downloaded-byte audit pending. Frozen #123 is an ancestor, 32 commits and 42 changed paths behind predecessor.

The runtime's legacy two-store review candidate must not silently select that layout when atomic enrollment or recovery artifacts coexist in the same runtime directory. New read-only lstat admission rejects the atomic database, its three sidecars and protected checkpoint even if malformed or incomplete; ambiguous inspection denies. Checks occur before trusted identity/passphrase verification and around review return boundaries. An observed conflict invalidates the local review session; logout remains available. No store is migrated, deleted, activated or selected as fallback, and no dispatch or commercial authority is granted. This is an observation in the same runtime directory, not global layout discovery, continuous locking, authenticated migration or privileged rollback resistance. The atomic disabled store remains separate and is not wired into runtime login.

Four new integration regression methods cover callback-time and confirm-return conflict, all five marker names before KDF, and a non-file checkpoint marker. Private reconstructed observation helper harness with real temporary filesystem: eight expected failing subcases on predecessor, 5/5 test methods on corrected helper (including dangling link and inspection error); Python 3.10 grammar compatibility checked for harness. Full checkout DNS unavailable; complete integration tests not executed locally, hosted successor results pending. No independent QA claim.

Operative PR #116 and pinned adaptation documentation reviewed read-only; no code ported. Skills catalogue empty; Vercel Hobby and Supabase healthy project inspected read-only; no new dependencies or spending. Formal accepted gates 0/42; retain all frozen candidates. Next: exact successor CI, positive native checkpoint owner-machine evidence if not yet obtained, independently reviewed single-store runtime authority design, end-to-end offline acceptance.

## 2026-12-16 — reciprocal atomic enrollment layout admission (E19/E31/E36/E37/E38; H06/H07)

Predecessor b36c37382fc26a35f9d8a597441b04467d63221e: [Windows 49917303086](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49917303086), [Python PR 49917303024](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49917303024), [Python push 49917283472](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49917283472) succeeded. Windows 3706 tests collected, 3700 passed / 6 skipped; Python PR each version 3706 collected, 3602 passed / 104 skipped. Native positive checkpoint still skipped; previous conflicting legacy runtime admission regressions passed. Five packaged diagnostic steps recorded in unsigned v3 manifest. [Artifact 17053248968](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49917303086/artifacts/17053248968) metadata ZIP SHA-256 65eb00f74fa1487b06795ed5c5c263e63fbd6c778d1fa808e6565983b4b5bf8f, executable hosted manifest 0397a96bcd9130ecc890f0fd1da74d252a498e01633e3acab9a9f46051cf610d. Checkout cc2d3332d84aa035d00a8ac9f20ac4ea0d9c7680 tree 22d0391a8868a2c746be2b64131b970570206e54 compared to intended head, zero changed paths. Independent downloaded-byte verification of this new archive pending. Frozen #123 ancestor, 33 commits / 42 paths behind predecessor.

Reciprocal admission: atomic native observations now reject either legacy database and all six associated sidecars before and after native storage observations, with a final check after checkpoint validation and before COMMIT. No migration, repair, deletion, automatic retry, login, role activation or commercial authority. Existing same-directory legacy artifacts are preserved. This is scoped observation, not continuous storage locking or proof against privileged rollback. Three new recovery integration regression methods cover existing legacy names, late precommit marker rollback, and read-only conflict denial. Private reconstructed filesystem/SQLite boundary probe (not full repository) reproduced 11 expected failing subcases without the guard; 5/5 methods passed with the guard, Python 3.10 grammar checked. Full local checkout DNS unavailable; actual repository integration tests await hosted CI. No independent QA claim.

Exchange #2, Operative #116 and H01–H08 documentation reviewed read-only; Mem0 pinned manifest 8096993d69396bf97311249206915cadb2eb998f inspected; no dependency adopted. No cloud writes or spending. Formal acceptance 0/42. Next: exact-head CI, positive owner-machine checkpoint result, single authoritative store design, integrated offline release review.

## 2026-12-16 — Windows checkpoint evidence and offline quotation review (E16/E19/E25/E36/E38)

The owner reported a pass for the matching-default-owner checkpoint recovery
fixture at `0607c3cf461ed133dc8838d44bc99821ce0920c9`. The mismatch case
skipped on that machine. [Windows CI on the same revision](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49890724187/job/153750690891)
passed the mismatch case and skipped the matching case. The process restart
test used real DPAPI with simulated ACL observations. This closes the earlier
request for complementary fixture results on that revision only.

[Windows CI on da996d7](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49927838836)
passed 3,703 tests with six skips, including the matching-owner case. That
revision adds precommit checkpoint validation and storage layout checks. The
downloaded [unsigned v3 preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49927838836/artifacts/17059461824)
passed strict ZIP and bundle checks, including all six members, recovery
declaration and exact CI checkout pins. ZIP SHA-256
`d79265bfefbd3df4c1975c8410ebb75bba5bd920b3667332697db961f7e8bf3c`.
This artifact predates the quotation review changes below.

### Saved requests for quotation

The private RuntimeGuard review path now reads an existing Operator draft
and recipient declaration by plan, draft and recipient ID. It returns local
preview text for a trusted controller to display verbatim. A separate
explicit confirmation consumes one preview. Both operations reread the
history, compare the exact UTF-8 rendering and recipient identity, and
check the owner session and offline Governor policy before returning.
Different evidence changes the recipient identity even when the displayed
mailbox and text stay the same. A generic review cannot confirm a saved
quotation preview or vice versa.

The review covers historical records only. It does not establish current
eligibility, mailbox control, contact permission or proof of what a human
saw. Sequential checks cannot guarantee a simultaneous snapshot across
stores. No acknowledgement is written. There is no desktop login, activation
of disabled enrollment, network action or dispatch. Independent acceptance
and owner-machine verification remain open. Accepted gates remain 0/42.

## 2026-12-16 — final local review freshness (E16/E25/E36/E38)

Predecessor `46b63e41c2c0a6f50e3572f96c503a0225b7ae0f`:
[Windows 49943390160](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49943390160),
[Python PR 49943390144](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49943390144)
and [Python push 49943383129](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49943383129)
completed successfully. Frozen #123 remains unchanged (35 commits / 43 changed
paths behind predecessor; no divergence). No acceptance inferred.

The saved RFQ return boundary rereads history after preparing consent. The
predecessor could return a token whose original 30-second deadline elapsed
during that read, or metadata after a revocation observed by the final policy
boundary but not resampled by the coordinator. Reuse RegistrationConsent's
nonrenewing freshness check at preview return, burning failed previews; after
confirmation recheck the session again after policy. Four synthetic integration
tests cover expiry on final rendering, unchanged deadline, late revocation for
saved confirmation and generic preview. This is bounded observation, not
atomic admission or a guarantee against changes after the last observation.
Confirmation is still a historical match at consumption, not a dispatch permit.
No UI exposure, real enrollment, outreach or live authority.

Private reconstructed return-boundary probe (fake coordinator and storage)
reproduced predecessor stale returns and passed four methods covering the
candidate's final sequence; Python 3.10 grammar check passed for that probe.
Full checkout unavailable because github.com DNS resolution failed in the
local shell; complete integration tests not locally executed. Hosted evidence
pending, independent QA pending, accepted gates 0/42.

### Deferred stronger model candidates (GRI-7)

Owner asked about GLM-5.2. Official [Z.ai release](https://z.ai/blog/glm-5.2)
and [MIT model card](https://huggingface.co/zai-org/GLM-5.2) advertise open
weights. [Ollama's listing](https://ollama.com/library/glm-5.2) is cloud-only
and lists 756B parameters: even a theoretical 4-bit weight floor is 378 GB
before runtime overhead. Do not pull it or use a cloud alias in the local
worker. On the owner's existing machine prioritize the installed Qwen3 4B/14B
baseline; optional single-model, short-context candidates after the offline
release are [gpt-oss:20b](https://ollama.com/library/gpt-oss) (14 GB package),
[Qwen3.5 9B](https://ollama.com/library/qwen3.5) (6.6–7.6 GB) or 27B
(17–20 GB), and [GLM-4.7-Flash](https://ollama.com/library/glm-4.7-flash)
(19 GB). These are package sizes, not runtime memory or verified throughput.
No candidate is installed, licensed for this particular deployment after
independent review, benchmarked, or authorized to replace the existing pin.
Before enabling a candidate, inspect model and runtime exact digests/license,
reject cloud-backed aliases, benchmark identical synthetic evidence cases,
record JSON validity, unsupported claims, hold preservation, latency, peak
RAM/VRAM and bounded failure behavior; use deterministic fallback and no
external model tools. No provider API, external data upload, paid inference,
or model-issued authority. Existing release gates take precedence.

## 2026-12-17 — Compare local evidence with a saved recipient (E19/E24/E25/E32/E38)

In Operator, leave the supplier form empty and choose **Refresh saved
drafts**. Select a saved quotation with a pinned supplier and open **Local
correspondence**. This opens read-only history, including after a restart.
Select a saved recipient and choose **Compare evidence…** to pick one local
file. To create records, return to Operator and reenter the original supplier
declaration. A partially completed form still requires correction. The result shows the recorded and observed SHA-256 hashes and sizes.
The selected file must be readable, nonempty and at most 16 MiB. Cancel,
change selection or halt to clear the previous display. The comparison
does not save the selected path, copy file contents, open a thread or send
a message. Matching bytes do not establish authenticity or contact permission.

The runtime opens the exact saved draft and recipient read-only before and
after the comparison. The desktop checks the selection across the file
dialog and result. An Operator comparison invalidates a pending owner
preview. A fresh review is required for any subsequent owner confirmation.
The result describes the bytes at inspection time. File and history reads
are sequential and do not constitute a cross-store lock.

The 37-stage Genesis diagnostic now checks the selected evidence before
backup and again against restored history. An unrelated file must produce a
mismatch. The two files are supplied separately from the backup. The report
schema stays unchanged. Earlier packages did not perform these comparisons.
The desktop smoke test exercises match, mismatch, cancellation and missing
file handling.

### Verified predecessor

At [449be26](https://github.com/S4-cyber/Nexus-Exchange/commit/449be260ccb9fdbd5a963d3475bbce5808c02d07),
[Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49947105330)
passed 3,720 tests with six skips. The [PR checks](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49947105301)
and [push checks](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49947097775)
passed. The [unsigned archive](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49947105330/artifacts/17068237052)
passed strict v3 ZIP and bundle checks against the exact build and manifest.
All 258 source files matched after accounting for checkout line endings.
Genesis matched the local report in full. The ZIP SHA-256 was
`252201ed27de8741a82f842062fc385f438a7da580f88913608025ee2e40af70`.
This evidence predates the evidence comparison changes. Formal acceptance
remains 0/42.

### Operator GUI regression in the read-only reopening drill

[Windows run 50089051313](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50089051313)
on `6fbae79418d0a2a4a7ed0ecf6eab94c4b53a7e9b` passed 3,734 unit tests with
six skips, then failed in the source GUI test. Clearing the supplier fields
correctly clears the draft preview. The test had reused that variable for
the acknowledged record, so the second open attempted to read a cleared
preview. The later temporary-directory cleanup error followed this exception.

The drill now keeps the acknowledgement separate, checks that the preview
is cleared and the saved draft is selected, and opens both views through
the same Local correspondence callback. That callback reads the saved draft
again each time. A local test harness using actual Tcl variable traces and
stand-in graphical widgets reproduced the failure, then completed the two
opens with readback. Native source and packaged GUI verification remain
required.

## 2026-12-17 — Advisory review through restore (E15–E17, E31–E32, E38–E40)

### Verified frozen baseline

[PR #124](https://github.com/S4-cyber/Nexus-Exchange/pull/124) targets main
at source revision `e1c4d41ef671bccbae24fbaaebac440dc4c9381d`. The
[Windows job](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50096223171)
tested checkout `76916f19e2405ffebf76ecd509171586d8de7ae5`, whose tree
`40898c7752eee2df7092bee5b63ae7e2c00c543a` matches the candidate.
Windows passed 3,734 tests with 6 skips.
[Python 3.10 and 3.13](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50096222835)
each passed 3,636 with 104 skips. The push workflow also passed.

The downloaded [unsigned Windows preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50096223171/artifacts/17136648277)
matched SHA-256 `57f255cf7973955778b1fa74d5a50ed62f0709ad7291cd6ed9e994653335edeb`.
Verified all six archive members, run and checkout identifiers, the strict
v3 manifest with recovery smoke, all 258 source entries allowing Windows
line endings, and an independent matching 37-check Genesis run.

### Advisory branch reconciliation and successor

Compared both five-commit histories from `80ac719` to the frozen tree.
For [#109](https://github.com/S4-cyber/Nexus-Exchange/pull/109) at
`3a23cd7`, 10 of 25 changed paths matched byte for byte. For
[#110](https://github.com/S4-cyber/Nexus-Exchange/pull/110) at
`825d1f9`, 12 of 26 matched. All original named functions and classes in
the differing advisory, runtime and backup modules remain present. The
three original scope integration tests and six original child process tests
passed directly against the integrated implementation.

The desktop retains the halted recovery control, recovered counts,
reservation and resume drill, and standalone child smoke. It also tests a
confirmed review and shutdown through the actual workspace. The current
workflow covers the four added review targets. The current ledger rejects
unexpected triggers before writing. The rollback test now injects a second
write failure directly, with separate coverage for trigger refusal.
This review covers the advisory paths only. It does not certify every
divergent file or authorize merging either older branch.

On [PR #120](https://github.com/S4-cyber/Nexus-Exchange/pull/120) the
[new Genesis checks](GENESIS_INTEGRATED_DIAGNOSTIC.md) require a synthetic
review tied to the same saved plan, followed by exact restoration and
refusal of replay. Both entry points require a consistent worker receipt.
A test with a genuine child reply and a contradictory model execution flag
reproduced premature completion. The runtime now checks the receipt and
reconstructs its entire review from the reserved request and reply after
the supervisor joins, before clearing the durable launch marker. Independent
review also prompted negative controls for conflicting nested digests,
unexpected authority, restored status flags and a zero review digest.
The focused suite passed 112 tests on Python 3.13. Full successor CI and
independent acceptance must be recorded separately from the frozen build.

The release roadmap remains at **0 of 42 independently accepted**. Next
evidence includes consolidated independent review, trusted owner login
and approval, contained model evaluation, and owner-machine installation,
recovery and rollback. No production permission, activation or added cost.

## December 17, 2026 — Windows regression and packaging time budgets

E03/E04/E38–E40, H07 · GRI-5/GRI-10

[5fb81fb](https://github.com/S4-cyber/Nexus-Exchange/commit/5fb81fbe836947f5940a1004637971141a257b9f)
passed [Python 3.10 and 3.13](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50198273363).
The [Windows build](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50198273419)
spent 811.971 seconds of its 15 minutes on regression. It ran 3,794 tests,
3,788 passed and six skipped. Source GUI, recovery, Genesis, packaging and
inventory steps succeeded. The job was cancelled at the time limit during
packaged smoke checks. There was no upload. Do not attribute the earlier
Windows archive to this commit.

The successor adapts the Windows regression matrix, runner and tests from
[PR #125 at f030739](https://github.com/S4-cyber/Nexus-Exchange/commit/f03073911d8165180a7e99560fbaf21729a21e73).
Original branch filters are retained. The runner path also triggers preview
checks. No inference or extra service workflow is included. Four separate
Windows jobs run the complete discovery set partitioned by module. Estimated
durations affect placement only. A stable hash assigns unlisted modules.
Discovery errors, empty groups and test failures remain errors. All four
jobs must succeed before the separate build job starts. Each job keeps the
15-minute limit. Pinned actions, read-only permissions, source and packaged
checks, strict v3 validation and the upload step are unchanged.

To reproduce locally, run the full discovery command in AGENTS.md. Then run
`python -m tools.dev_checks --shard N --count 4` with N from 0 through 3.
Compare discovery totals across all four groups on the same platform and
revision. Sum the four selected counts and skip counts. Use the final runner
summary in each log because some fixtures intentionally capture nested test
runs. Do not use focus filters for CI or remove repeated discovery instances.
Local comparison found 3,799 instances and 3,772 unique IDs. Each instance
was assigned once. The 27 repeated IDs predate this change.

Private Python 3.13.5 regression and four-group execution each passed 3,695
tests with 104 skipped. Group sizes were 889, 961, 973 and 976, with 6, 47,
22 and 29 skips respectively. The packaging-dependency test failed before
the workflow change. All five runner tests passed after the change, including
an independent check with Python 3.12. Hosted Windows results must be checked
on the successor revision. No formal gate accepted, 0/42.
