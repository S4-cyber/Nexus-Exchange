# agency-agents adaptation (review-only)

## Attribution and pinned review

This proposal adapts **coordination concepts** from [msitarzewski/agency-agents](https://github.com/msitarzewski/agency-agents), MIT licensed. Upstream reviewed at commit [8ae6164602c95ca78828b148b9052460ee426885](https://github.com/msitarzewski/agency-agents/commit/8ae6164602c95ca78828b148b9052460ee426885).

Copyright (c) 2025 AgentLand Contributors. Upstream [MIT license](https://github.com/msitarzewski/agency-agents/blob/8ae6164602c95ca78828b148b9052460ee426885/LICENSE) permits use/modification with attribution and preservation of copyright/license notices for copies/substantial portions.

Key consulted sources: `strategy/nexus-strategy.md`, `strategy/coordination/handoff-templates.md`, `specialized/agents-orchestrator.md`, `testing/testing-reality-checker.md`, `security/security-ai-generated-code-auditor.md`, and `engineering/engineering-autonomous-optimization-architect.md`.

## Adopted ideas

1. Structured context handoff with named sender/receiver, objective, constraints, acceptance criteria and evidence references.
2. A maximum of three attempts before escalation.
3. Evidence-referenced review gate before advancing a **workflow stage**, with independent verification required before a release or privileged action.
4. Named reviewer and separate executive/approval authority outside the agent message.
5. Explicit acknowledgement of missing evidence rather than synthetic progress percentages.

## Important limitations

The upstream repository contains specialized **prompts and playbooks**, not a validated production agent runtime or a brokerage/trading subsystem. The proposed module is locally testable, deterministic and **not wired into any active execution path**. A string naming an agent role, an evidence reference, or an agent-issued verdict is not authority or verification. `review_handoff(...)=ADVANCE` means eligible for the next non-privileged review stage only.

Imported third-party instructions are data/reference material, not governing commands. Never let a prompt from external content create new runtime privileges.

## Safe next integration

- Introduce an independent evidence verifier that binds criterion IDs to immutable, locally verifiable test artifacts; do not trust self-declared PASS.
- Bind task transitions to a durable, replay-safe journal and idempotency key.
- Measure the dev/QA loop and cap retries, execution time, token spend and third-party API usage.
- Attach approvals to an authenticated **human or independently authorized server-side policy**, never an agent-controlled field.
- Require security scans for tool-call injection, stored secrets, role escalation and untrusted documents.
- Keep review isolated until all original project acceptance gates and regression suites pass.

## Exchange-specific mapping

- Upstream orchestrator -> proposed Council task coordinator, limited to research/simulation.
- Scout -> opportunity discovery and source provenance; no unsolicited outreach.
- Evidence Collector / Reality Checker -> independent source verification and release QA.
- Legal Compliance Checker -> license/authorization checks, not legal advice or certifications.
- Optimization Architect -> strict read budgets, bounded retries and circuit breakers.
- Operator -> draft-only correspondence and mock document handling until explicit permission gating and applicable licenses.

This increment is **supporting scaffolding** for roadmap E13-E16, not acceptance of those gates. Scout PR #1 and its separate CI remain independent; do not merge both blindly.


## 2026-12-10 — criterion-specific artifact admission (E15/E27/E38)

The optional `review_verified_handoff` checks a versioned SHA-256 binding of the validated entire handoff (including attempt) and exact criterion-to-artifact digest matches. The caller must provide independently trusted pins and verdict; never obtain these from the proposing agent. Only bounded immutable byte artifacts (1 MiB per criterion, at most 16 criteria) are accepted; incomplete or changed evidence holds, final unresolved attempt escalates. The legacy reference-count API is unchanged and is not an evidence verifier. No runtime wiring, authentication, semantic validation, persistence, replay prevention, network or commercial authority is provided. Eight new focused fixture tests passed locally against the reconstructed exact predecessor module; eight initially errored on missing API. Python 3.10 grammar checked; full checkout DNS unavailable; hosted regression and independent review pending. Formal acceptance remains 0/42. Next: bind trusted reviewer provenance and durable attempt journal to the actual Council runtime; preserve default-deny Governor. Operative PR #116 was read-only audited; its reference count is not independent verification, so no code ported.

## 2026-12-10 — durable offline QA attempt journal (E15/E18/E31/E38; H03/H07)

The optional `handoff_journal` records one verified outcome per task/attempt in a caller-owned dedicated private SQLite database. Explicit initialization; BEGIN IMMEDIATE serializes competing writers. Attempts start at one, proceed sequentially only after RETRY/NEEDS_EVIDENCE, keep the original canonical scope, and stop after ADVANCE or ESCALATE. A valid held review consumes an attempt; invalid input does not. New scopes require new task IDs. Replays are rejected, not returned as a second advance. Only task identifiers, attempt, scope/handoff/review digests and outcome are retained; no artifact bodies. No runtime wiring, authentication, authority, tamper-proof storage, backup rollback detection, tenant isolation or downstream exactly-once dispatch. A crash after commit before delivery requires separately designed reconciliation. The store must be trusted; retain only opaque non-personal IDs. Deletion/retention policy and authenticated reviewer identity are outstanding.

Predecessor 8ac36f509c1ca2f7059bf0f1407681657299d1b1: hosted Windows 3067 collected, 2 skipped, zero failures (https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48624189079); Python 3.10 and 3.13 each 3067 collected, 86 skipped, zero failures (https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48624188930); push CI also succeeded. Local Git clone DNS-blocked. Reconstructed exact predecessor handoff module (blob 0563055c1465ec82b8d6ab49289e9206236c677f). Eight new tests initially errored on missing module, then a test fixture connection-lifetime error was corrected privately; final 8/8 passed on Python 3.13.5, including real disk reopen, competing connections and rollback. Python 3.10 syntax checked before fixture correction; full hosted successor checks pending. Operative #116 source and pinned MIT upstream handoff template/license read-only reviewed; no imports or port. Formal gates 0/42. Next: authenticated reviewer and scoped retention/recovery integration; independent review and consolidated release.


## 2026-12-10 — E15/E18/E19/E31/E37/E38 journal storage boundary (H03/H06/H07)

Exact predecessor ef884bf20ada038567d8da17c1404a8b4d77d305: [PR Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48636166960), [push Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48636154424), [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48636166895) succeeded; observed PR job logs ran 3075 tests each, 2 Windows skips and 86 skips per Python job, zero failures. All eight new journal tests passed in each PR job. [Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48636166895/artifacts/16450659581), 14854838 bytes, not independently downloaded.

Five new regressions reproduced on exact predecessor source: temporary table shadowing allowed a second ADVANCE, an ignored insert returned ADVANCE without persistence, unsafe disk sync was accepted, canonical Council task namespace was accepted in the standalone journal, and foreign-key coupling was not rejected. Require ordinary main table, deny temp shadow, main/temp mutation triggers and inbound/outbound main foreign keys, require persistent disk journal mode and FULL/EXTRA sync, qualify main reads/writes, verify insertion count. In-memory fixtures remain nondurable. Reserve COUNCIL. namespace (case insensitive) for existing CouncilAttemptStore; do not create parallel Council attempt accounting or wire this optional journal as its replacement. The existing abort-trigger rollback fixture now injects an actual denied INSERT via SQLite authorizer because triggers are rejected earlier. Local exact reconstruction: baseline 8/8, red 5 failed/8 passed, green 13/13 in 0.097s (Python 3.13.5), 3.10 grammar checked. Full checkout DNS blocked; successor CI pending. Trusted connection/storage still required; no hostile DBA protection, authentication, global retention bound, rollback detection, or atomic external dispatch.

Operative #116 at ada0ffaf72cb971b3469ca34ef097a213acb7730, Exchange #2 and pinned agency-agents MIT handoff template inspected read-only; no code copied. Rechecked Mem0 8096993d69396bf97311249206915cadb2eb998f manifest and memory config: Apache-2.0, Python >=3.10, model/vector-store/telemetry dependencies, optional providers, incomplete transitive audit; defer installation, use existing SQLite. No external API/framework changes, no new dependencies, no cloud writes or additional spending. Vercel Hobby and Supabase healthy project read-only, skills catalogue empty. Formal main acceptance remains 0/42; canonical Council runtime, independent identity, source/branch reconciliation and release review remain separate requirements.


## 2026-12-10 — Python 3.10 rollback fixture compatibility (E03/E31/E38)

Exact predecessor `0cefb11364acea65bc98229739c4e8d49d74c0ab`: Windows [run 48646585342](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48646585342) passed (3080 collected, 2 skipped); [Python run 48646585420](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48646585420) passed on 3.13 (3080 collected, 86 skipped) but failed on 3.10 (one error, 86 skipped). [Push run 48646567381](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48646567381) independently reproduced that error. The rollback fixture attempted to disable an SQLite authorizer by passing None, a capability added in [Python 3.11](https://docs.python.org/3.11/library/sqlite3.html#sqlite3.Connection.set_authorizer). The next BEGIN was denied. This is a test recovery-path compatibility defect, not a demonstrated defect of the journal's production rollback.

The corrected test verifies the actual INSERT denial, inactive transaction and absence of any row, then closes the owned connection and reopens the same database to verify exactly one successful persisted review. It does not disable any production check or change production source. Local exact reconstruction verified the three original blob identities; 13/13 tests passed on Python 3.13.5 / SQLite 3.46.1 both before and after the correction (0.069 s and 0.061 s respectively), and 3.10 grammar parsing passed. Full checkout remained DNS-blocked and no local Python 3.10 runtime was available; the actual red evidence is the hosted 3.10 failure, not a local red test. Successor hosted verification remains required. No formal release gates accepted, no new dependency, and no live authority granted.

## 2026-12-10 — canonical Council write admission (E15/E18/E31/E38; H07)

Predecessor `3edc62a6b983af8d2c82e82754e03a5e78d0c08c` recovered Python 3.10 compatibility: [PR Python run 48658548741](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48658548741) passed both Python 3.10 and 3.13 (3080 collected, 86 skipped each); [push run 48658530707](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48658530707) passed; [Windows run 48658549074](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48658549074) passed (3080 collected, 2 skipped), including native GUI, fixture and Genesis self-tests, source tripwires and packaged executable self-test. Artifact 16461213319 is an unsigned preview, not release acceptance.

Rather than expand the optional handoff journal, this increment strengthens the active canonical CouncilAttemptStore: a task INSERT/UPDATE must affect exactly one row and the exact persisted record, including its audit relationships, must be read back and validated before the enclosing transaction may commit. This prevents ignored writes or detectable changed records from returning phantom registration, reservation, completion or recovery success; an ignored audit insert fails the linked-audit read-back. No change to the three-attempt policy, Governor, authentication or external authority. It does not protect a hostile database connection, prevent valid-history rollback or authenticate a reviewer.

Private extracted-method SQLite harness (Python 3.13.5, 3.10 grammar): predecessor 1 passed/5 failed; corrected 6 passed (0.008s). The harness used a simplified record decoder and audit boundary, not the entire application. Five real Council/ScenarioCouncil integration tests accompany the fix and await hosted execution. Full checkout DNS blocked; no local 3.10 interpreter. No gates newly accepted: main 0/42. Independent security, durable owner identity and semantic release-stack reconciliation remain required. Operative #116 and Exchange #2 reviewed read-only; pinned agency-agents MIT license/template inspected; Mem0 dependency manifest at 8096993d69396bf97311249206915cadb2eb998f rechecked (no installation or source import). No cloud writes, network permissions, paid scans or external actions.


## 2026-12-10 — canonical Council temporary-schema isolation (E15/E18/E19/E31/E38; H06/H07)

Exact predecessor `cd9c31755f25520987f9bc4fb58142f66bca061e`: [PR Python run 48668758324](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48668758324), [push CI 48668745082](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48668745082) and [Windows run 48668758326](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48668758326) succeeded. Observed job logs: 3085 tests each, 86 skips for each Python job, 2 skips on Windows, no failures. Windows native GUI, fixture, Genesis and packaged executable self-tests and source checks passed. [Unsigned preview artifact](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48668758326/artifacts/16467625138) available, 14855688 bytes, not independently downloaded.

SQLite resolves unqualified relation names against temp before main. The canonical Council ledger now refuses a case-insensitive temp table or view shadowing either of its two persistent relations inside the common transaction boundary, including read-only status and halted maintenance. Denial rolls back the owned transaction; unrelated temp objects remain permitted. This prevents a shadow ledger from hiding terminal attempts or substituting audit reads. This is not protection against a hostile connection, on-disk tampering, or rollback to a prior valid database. No change to three-attempt rules or execution authority.

Private real-SQLite extracted _atomic harness: red 2 failures/2 passes, green 4/4, Python 3.10 grammar parsed. Harness tests only transaction admission, not full application. Three actual CouncilAttemptStore regression methods accompany change; full local checkout DNS blocked, hosted successor verification pending. Main formal gates 0/42. Operative #116 source and Exchange #2 inspected read-only; pinned agency-agents MIT license and Mem0 8096993d69396bf97311249206915cadb2eb998f dependency manifest rechecked. No code ported, dependencies, cloud writes, or live authority. Vercel linked Hobby context and Supabase healthy project confirmed read-only; skills catalogue empty. Next: authenticated owner approval, canonical runtime recovery and consolidated independent release review.

## 2026-12-10 — canonical Council durability admission (E15/E18/E19/E31/E38; H07)

Exact predecessor `a83a73350fee51a55e30453ec7f94679f56cc8c8`: [PR Python 48678428088](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48678428088), [push Python 48678418958](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48678418958), and [Windows 48678427700](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48678427700) all succeeded. Observed job logs: 3088 tests each, 86 skips in each Python job, 2 Windows skips; zero failures; all three temporary-schema regressions passed. Windows native GUI, Genesis, fixture, source-security and packaged executable checks succeeded. [Unsigned preview 16471811207](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48678427700/artifacts/16471811207) available, not independently downloaded.

Council's common transaction boundary now rejects disabled or memory-only journaling for a disk-backed ledger and synchronization below FULL (including read-only inspection and halted recovery); ordinary DELETE/TRUNCATE/PERSIST/WAL and explicit in-memory fixtures remain supported, but OFF journaling is denied even for memory fixtures. It never changes caller configuration, and denial rolls back its own transaction before any ledger operation. This is a connection-configuration guard, not physical crash certification, tamper protection, authentication, or proof of storage durability; memory fixtures are not persistent. Three actual Council integration tests accompany it. Local extracted _atomic SQLite harness: four methods, five failing subcases before correction; four methods passed afterward (0.021s, Python 3.13.5), Python 3.10 grammar checked for the harness. Full clone still DNS-blocked; actual integration tests and full successor CI pending. Main remains 0/42 formally accepted, unprotected, PR #120 has no submitted reviews. GRI-7 remains In Progress. Operative #116 and Exchange #2 read-only reviewed; pinned MIT agency-agents license and Mem0 manifest checked, no dependency or source imported. No cloud writes or live authority. Next: authenticate owner approvals and consolidate independent release acceptance rather than equating test counts with gate completion.


## 2026-12-10 Pacific — canonical consent revision binding (E16/E36/E38)

Bind the offline SAM consent preview to a valid, stable trusted runtime revision sampled before and after canonical scope derivation and throughout the existing one-use monotonic-clock checks. Reject revision drift during prepare or confirmation, deny invalid initial state before scope access, preserve burn-on-consume semantics and never return dispatch or external authority. Private exact-source isolated unittest suite: baseline 7/7; red 8 passed/3 failed with four new tests; green 11/11 on Python 3.13.5, grammar checked for 3.10. All three predecessor source/test files matched Git blobs; successor two Python blobs checked against local fingerprints before publication. Full checkout DNS-blocked; actual runtime regression pending hosted CI. Predecessor 17b1ecfed980f49f8f419173416e8cc76f8f13e8 passed push 48703022442, PR 48703027928 and Windows 48703027838. Scope is still trusted-coordinator local consent, not authenticated human identity, durable approval or permission to dispatch. No dependency, paid infrastructure, live action or Operative change. GRI-8/E36 partial; formal release acceptance remains 0/42.
