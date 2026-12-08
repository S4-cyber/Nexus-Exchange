# Release-gate checklist — 2026-12-07 Pacific

Scope: Exchange review stack at verified predecessor [1736b6e](https://github.com/S4-cyber/Nexus-Exchange/commit/1736b6e2f970cb48b4b1495d6e8eda5e2cec6660), with successor GRI-7 recovery candidate. [ROADMAP.md](ROADMAP.md) remains the authoritative binary register; **0/42 formally accepted**, not 0% of engineering performed. Every checkbox below is intentionally unchecked until consolidation, exact-head evidence and independent acceptance. Status is a conservative reading of documented candidate evidence, not independent certification or proof that each earlier PR is included.

C = candidate with implementation/test evidence documented; P = partial candidate; O = acceptance capability/evidence outstanding. All need consolidated independent review.

| Accepted | Gate | Candidate status and remaining exit |
|---|---|---|
| [ ] | E01 | C — repository/reuse inventory; refresh exact pins on consolidated head |
| [ ] | E02 | P — preliminary license/security/dependency reconnaissance; full review outstanding |
| [ ] | E03 | C — unittest discovery in hosted CI; reproducible fresh owner checkout |
| [ ] | E04 | C — observed PR CI Python 3.10/3.13; consolidated head verification |
| [ ] | E05 | C — strict opportunity schema and malformed-input tests |
| [ ] | E06 | C — retained URL, time, digest evidence; independent source authenticity |
| [ ] | E07 | C — stable source IDs and deduplication; multi-provider verification |
| [ ] | E08 | C — normalized deadlines/currency; provider-specific validation |
| [ ] | E09 | C — owned offline procurement fixtures |
| [ ] | E10 | P — read-only adapters; authorized provider pilots |
| [ ] | E11 | P — bounded reads/retry/accounting/pagination; provider limits and live pilot |
| [ ] | E12 | C — stale/failure/source-hold handling; authorized failure drills |
| [ ] | E13 | C — deterministic Council scoring and exact-context review |
| [ ] | E14 | C — missing-evidence and rejection/hold reasons |
| [ ] | E15 | P — bounded handoffs/advisory; real contained worker and independent evidence |
| [ ] | E16 | C — default-deny Governor and scoped local policy; integrated authorization |
| [ ] | E17 | P — durable halt and synthetic containment; real worker drain and owner-machine recovery |
| [ ] | E18 | C — persistent local history, event and opportunity candidates |
| [ ] | E19 | P — SQLite isolation, DPAPI and retention tests; migration/backup/access isolation |
| [ ] | E20 | C — buyer/supplier declared profile schema; authentic identity verification |
| [ ] | E21 | C — Atlas matching and qualification holds; independent counterparty evidence |
| [ ] | E22 | C — modeled fee/cost/exposure; validated assumptions and sensitivity |
| [ ] | E23 | P — licensing review workspace; property adapter, issuer and legal scope validation |
| [ ] | E24 | C — local held RFQ and exact-scope draft preparation |
| [ ] | E25 | P — local threads, recipient review and read-only mail foundations; authentic recipient/consent |
| [ ] | E26 | O — actual isolated allowlisted browser harness not established |
| [ ] | E27 | P — bounded file/evidence reading; full extraction and untrusted input isolation |
| [ ] | E28 | P — local obligation tracking; independently reviewed contract templates |
| [ ] | E29 | O — verified signature sandbox/authority not established |
| [ ] | E30 | C — simulated invoice, receipt and reconciliation; not actual collections |
| [ ] | E31 | P — durable claims, idempotency and recovery candidates; integrated recovery/backup integrity |
| [ ] | E32 | C — 37-check owned Genesis synthetic lifecycle; independent integrated acceptance |
| [ ] | E33 | C — native source cards, Matrix and scoped views; owner-machine UX |
| [ ] | E34 | C — Council/task/history/Operator dashboards; consolidated UX |
| [ ] | E35 | P — modeled economics/exposure; dashboard and audit parity |
| [ ] | E36 | P — owner-bound local consent and protected records; authentic role authorization |
| [ ] | E37 | P — source tripwires and build inventory; independent security/dependency/secret-history audits |
| [ ] | E38 | P — 2731 collected, 2 skipped, zero failures in prior Windows run; sustained workload and independent failure injection |
| [ ] | E39 | P — hosted native/frozen smoke and preview; full authorized acceptance |
| [ ] | E40 | P — unsigned portable package and diagnostics; signing/install/upgrade/restore/rollback |
| [ ] | E41 | O — independent legal/commercial readiness review |
| [ ] | E42 | O — independently accepted consolidated release candidate, live actions gated |

## Critical path

1. L0 / GRI-5/6/9/10: consolidate review stacks and compare superseded branches; acquire reproducible executable checkout, freeze exact candidate, independent QA.
2. L1 / GRI-8: permitted read-only source pilots, persistent provenance and identity/retention review.
3. L2 / GRI-7/8/9: owner-exclusive advisory worker, enforceable cancellation/drain, authenticated approvals, encrypted memory/backup and recovery.
4. L3 / GRI-8: independently reproduce bounded end-to-end Genesis commercial simulation, browser/document/signature sandbox and draft oversight.
5. L4 / GRI-5/6/9/10: native usability/soak, security and packaging/restore drills.
6. L5 / GRI-9/10: independent gate-by-gate release and legal acceptance; no real commercial authority.
7. L6: separate approved lawful limited live pilot after E42. Not part of denominator.

Evidence: predecessor [push CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47987355507), [PR CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47987360919), [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47987361052) succeeded. [Unsigned artifact](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47987361052/artifacts/16136260122), archive digest d0e7bf8bd390ffeb37cedd45ac90462a10bb917cac8d2f87f6f89d2ad7868090, EXE digest d81cc46f31a4c4f5141ab3f0aae69520319ce7a9399ea627136539ac632a27da; locally compared both digests and ZIP CRC. Preview checkout tree 6e602aecd9c9d10daae8926a0e848cdafe480760 matches exact predecessor source tree. See [launch plan](LAUNCH_ROADMAP.md), [agent engineering](AGENT_ENGINEERING_ADOPTION.md), [local intelligence](LOCAL_OPERATOR_INTELLIGENCE.md).


## 2026-12-07 Pacific — GRI-7 claimed completion candidate

Predecessor [b75ebb7](https://github.com/S4-cyber/Nexus-Exchange/commit/b75ebb782eb4a725a3a56ffd29bb22501cdbaeb9): [push Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47989913699), [PR Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47989918655), [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47989918620) succeeded. Windows logs show 2691 run, 2 skipped, zero failures; GUI, fixture, Genesis, frozen checks and artifact upload passed. [Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47989918620/artifacts/16137170755); ZIP SHA-256 a4849dae29cd3dab74e71c419cb5c16ebce82e7d9797d5e3e662b22ebdd7b309 independently matched local bytes and ZIP CRC, checkout tree 688b3fa719fd35dab504eea12bed75663cccb91c matches predecessor tree. No new preview for successor yet.

Add an offline claimed-completion bridge requiring an exact durable receipt, freshly rebuilt reserved request body digest, and unchanged second receipt snapshot before existing Council review. Missing claim, changed body/model/receipt, halt or missing drain denies review; no dispatch, retry, marker clear or permission grant. Keep prior lower-level helpers for offline compatibility; future owner must use the claimed path and serialize both databases and worker lifetime. Not proof of transmission, inference, server identity, worker drain or cross-database atomicity.

Private focused harness: 29 passed (9 new + 20 prior claim/recovery tests), real disk SQLite receipts and markers with mocked preparation and completion and minimal local Governor substitute; full checkout and integration suite not locally executed. New real Council/ledger integration test included for hosted CI. E15/E17/E31/E37/E38, H06/H07 remain partial; 0/42 formally accepted. Existing #120 draft only, no deliberate remote red. Next: hosted exact-head integration and Windows regression, then owner-exclusive lifecycle and OS drain/containment; reconcile #109/#110 diverged stacks before release. GRI-7 remains In Progress. Operative #116 agent handoff reviewed read-only, no port; OCDS ocdskit pinned 6f9b86327dd0547c7ba4f234b22a1309247fcf74 metadata BSD-3-Clause / Python >=3.11 and dependencies inspected, not a core Python 3.10 dependency; license text, security audit and benchmark not established. Vercel team and linked projects found, Supabase Nexus active; no provisioning or cloud writes. No new dependencies, spending, live commercial action or Operative changes.

## 2026-12-07 Pacific — GRI-7 halted recovery reconciliation candidate

Exact predecessor [2382194](https://github.com/S4-cyber/Nexus-Exchange/commit/2382194975ba6653525fea2dd5fbbc6f751fc464) passed [push Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47991861314), [PR Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47991867686) and [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47991867725): Windows logs show 2701 run, 2 skipped, no failures; claimed-completion real Council/ledger test and native/frozen/Genesis checks passed. [Unsigned artifact](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47991867725/artifacts/16137294189) downloaded and ZIP CRC verified; local archive SHA-256 f75956e6cd366996e23d33b428d8ff53b17ce1aaa52ae6e32258ef01b1e11226 matches hosted digest; EXE SHA-256 0bd9274cdf3cba8cb4b24ad793ef60f5d7413c719bf7ff2145c95e2953efa8a3.

New candidate: halted, read-only latest-ticket reconciliation of durable ledger and marker/claim, double-read drift checks, BLOB identity alias denial and rejection of a reviewed Ollama attempt without a receipt. Both claimed and unclaimed states remain held; no proof of drain, replay protection against restored data, cross-database atomicity, or permission to clear/retry/dispatch. Six real SQLite/Council integration cases proposed; DNS blocks full local checkout, so red/green and local regression not performed this cycle. Publish coherent code and tests together for hosted verification. E15/E17/E31/E37/E38 and H06/H07 remain partial; 0/42 accepted. Next: exact-head CI, exclusive worker containment and owner-machine recovery tests, consolidation. Re-reviewed Operative #116 agent handoff (no port; bounded references are not evidence), and OCDSKIT 6f9b863 (BSD-3-Clause, Python >=3.11; do not introduce into Python 3.10 core). No new dependencies or cloud changes.


## 2026-12-07 Pacific — GRI-7 ledger identity admission

Exact predecessor [1d4b9b9](https://github.com/S4-cyber/Nexus-Exchange/commit/1d4b9b9dac4a6e86b90fbcbd9a9d89fc118e7abf) passed [push CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48008038162), [PR CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48008043008) and [Windows CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48008043054). Windows: 2707 collected, 2 skipped, zero failures; Python 3.10 and 3.13 each 2707 collected, 72 skipped, zero failures. The six recovery cases passed. [Unsigned Windows artifact](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48008043054/artifacts/16144677999) downloaded, ZIP CRC clean, archive digest 035decd8d4f1c8b6e0538d4dbda10ad70eee43d7cc572b3d9bf764a51216ec17 matches hosted digest, EXE digest 1c18862e4f4a93d1ba4af7fb678bd7766c28ee2e3cde588b5558a007b92b4fb8.

Normal ledger reads previously looked up only TEXT plan identities; a corrupt BLOB-only alias could appear absent and reset the three-attempt budget. Search both storage representations in a bounded query and reject non-TEXT or ambiguous matches. This applies to preview, status, reserve, completion, failure and recovery. No mutation or auto-repair of corrupt data; no change to dispatch authority. Two real store regression methods cover an escalated BLOB-only plan after reopen and a dual alias across read/write paths. Adjust the existing corrupt-key runtime test to require direct read denial for the same-plan alias. Private SQL-method harness on disk-backed SQLite: red 3 failures of 5, green 5/5; semantic decoder and pin helpers were minimal stand-ins, not a full repository checkout. Full suite still requires hosted CI because GitHub DNS lookup is blocked locally. This is corruption resistance, not protection against malicious database administrators, deletion, rollback or cross-database races.

GRI-7/E15/E17/E31/E37/E38/H06/H07 partial; no formal gate acceptance (0/42). Existing draft #120; #109 and #110 still diverged (332 ahead, 5 behind each at predecessor); no merge. Operative #116 handoff inspected read-only, no compatible port needed. OCDSKIT 6f9b86327dd0547c7ba4f234b22a1309247fcf74 license text BSD-3-Clause and Python >=3.11 dependency metadata reviewed; no adoption, transitive security review or benchmark. Skills registry empty; Vercel hobby team and Supabase Nexus project observed, no cloud writes. No paid services, inference, commercial execution, or Operative writes. Next: verify exact-head CI, contain the real worker under exclusive ownership, and consolidate parallel review stacks with independent acceptance.


## 2026-12-08 Pacific — GRI-7 ordinary ledger storage admission

Exact predecessor [43aeca0](https://github.com/S4-cyber/Nexus-Exchange/commit/43aeca06b5674bde65729024638efd5bbbddcc56) passed [push Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48015780758), [PR Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48015791571) (3.10/3.13) and [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48015791377). Windows logs: 2709 run, 2 skipped, no failures, source/native/frozen/Genesis checks passed. [Unsigned ZIP](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48015791377/artifacts/16148180561) independently downloaded; CRC clean; archive SHA-256 c7340b12e499ad2903075fea516c7cd4d8aa27564d6f4bdc266d8133fc933be1 and EXE SHA-256 890723b7eb96a632caf4651231447fde84640350b6bfe0d927449b6805d29ac6 matched hosted archive digest and bundled EXE manifest. Preview checkout tree eaf7347c916edb53603dd2463a691448cd632c34 matches exact predecessor source tree.

Candidate (E15/E19/E31/E37): SQLite virtual tables appear as type=table in sqlite_master but use module-controlled storage rather than an ordinary b-tree. Require a positive rootpage before reading or mutating the advisory ledger. Preserve ordinary rowid and WITHOUT ROWID fixtures. The exact predecessor guard blob was reproduced in a local harness: red FTS5 test failed both read and write admission; green both new tests passed against real SQLite. Full checkout still DNS-blocked; full hosted regression pending. This is not general database tamper protection, worker containment or acceptance. No runtime inference, new dependency, migration or external authority. Next: exclusive native worker launch/drain and consolidation, with independent backup/recovery review. Formal gates 0/42.

## 2026-12-08 Pacific — GRI-7 one-shot created-worker resume admission

Predecessor [a3d2239](https://github.com/S4-cyber/Nexus-Exchange/commit/a3d2239330f52f66163a0af59a44b8dcec251667): [push CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48025194932), [PR CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48025204185), [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48025204284) successful. Windows log: 2711 collected, 2 skipped, no failures. [Preview artifact](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48025204284/artifacts/16151094103) archive SHA-256 babd9dd326d991850338d3b98ebadedfab21712e4c61735cae1b3d5ffbd68923, executable SHA-256 23a19a2b616d2ed322d5e28f5a7ac7629d622d9babf064cf6a254b96d34295f2; downloaded archive digest and CRC verified.

Candidate: private owner-thread single-use resume callback binding for a creation-time member with its exit observer already bound, exact owned handles, literal consent, fresh membership and halt checks, strict previous suspend count. Any ambiguous result or halt after invocation requires owner cleanup, never another resume. Seven focused synthetic methods passed locally after missing-method red; existing source reconstructed with matching Git blobs, not a full checkout. Added Windows-only owned synthetic creation/resume/drain fixture; hosted verification pending. This does not wire a native adapter, authenticate consent or prove process identity, server drain or real inference. No model, dependencies, live actions or new authority.

GRI-5 consolidation reconnaissance at predecessor: #109 and #110 both diverge (334 ahead/5 behind; shared merge base 80ac719f617f4c594212968d545aca12e320683e). All files changed by either branch since that base exist at predecessor, with exact blob matches on some and further changes on others. No missing path delta, but semantic reconciliation still necessary: desktop, runtime guard, backup, advisory ledger/process, workflow and related tests differ. Do not merge blindly or close branches on file presence alone. Full local checkout still DNS-blocked. 0/42 accepted.

## 2026-12-08 Pacific — GRI-7 owner-thread lifecycle candidate

Exact predecessor [f65b645](https://github.com/S4-cyber/Nexus-Exchange/commit/f65b645f38c8bbebfb831e1fa5535005f25373d9) passed [push Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48036245142), [PR Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48036252232), and [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48036252233). Windows log: 2719 collected, 2 skipped, no failures, including native creation-time single resume/drain. Source, GUI, fixture-process, Genesis and frozen checks succeeded. [Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48036252233/artifacts/16156698815) downloaded and checked: CRC clean, archive SHA-256 84fa42a6f0b37613051653ccb5543c5eaf8cf7172653147a33f3b29f2e9535dd; EXE SHA-256 47ae7275ff2ec36243d44366c7c054edfcf1f0dbcbc93263203407cc475636ca matches bundle manifest; checkout tree matches exact predecessor.

New candidate requires the creating thread for assignment/adoption, querying, termination, draining, exit observer binding, confirmation and close, before any native callback or state mutation. Other threads signal the future coordinator; they cannot directly access handles. Three focused real-thread tests against exact reconstructed source reproduced cross-thread access on the predecessor (six failed subcases and a consequential error after foreign close) and passed after the fix. Local test adapter is a mock, not native containment; full checkout remains DNS-blocked. Hosted exact-head verification pending. No new native runtime entry point or model invocation. Next: integrate owner-thread cancellation signalling, bounded native cleanup and reservation reconciliation in a fixed synthetic worker before real inference; independent review remains necessary. GRI-7/E15/E17/E31/E37/E38/H06/H07 partial; 0/42 formally accepted.

## 2026-12-08 Pacific — GRI-7 one-attempt cancellation candidate (E15–E17, E31)

Predecessor [272171a](https://github.com/S4-cyber/Nexus-Exchange/commit/272171ae71c1a4842e24615e0efb4d04a0dd4e96) passed [push Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48046474250), [PR Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48046484744), and [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48046484795). Windows logs: 2722 collected, 2 skipped, no failures; all three owner-thread tests passed. [Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48046484795/artifacts/16161627702) locally checked: CRC clean; archive SHA-256 fcfd72a72d227cc14b2d2b89737fce986b622d154b49531a374d40c8349500ee; EXE SHA-256 7dcbc1a31b5a414f0b9a2c3790532fc3fce2244ffb30d4b1d17788dd77061648 matches manifest; checkout tree a7b8d13225f683e77271947d45d888d812830b8d matches predecessor.

Candidate: private one-attempt monotonic cancellation latch; any cooperating thread may signal stop but only the owner reads durable halt. Unknown/failed/reentrant reads latch stop; interruption latches before propagation, and a cancellation during the read is rechecked. No reset, handle access, worker drain proof or authorization; owner polling remains cooperative and a stop racing after the final check must still trigger cleanup. Eight focused real-thread unit methods passed locally after private minimal-candidate red; full checkout DNS-blocked. Added a repository integration method composing existing job admission and cleanup with cancellation before/during resume; hosted verification pending. No native runtime entry point, real model inference, external authority or new dependencies. No accepted gate changed. Next: join owner cancellation, job termination/exit observation and durable reservation in the coordinator; independently verify actual native failure handling and consolidate review stacks.


## 2026-12-08 Pacific — GRI-7 bound worker orchestration candidate

Predecessor [7ead1b4](https://github.com/S4-cyber/Nexus-Exchange/commit/7ead1b40a81126a0bbd17581caf854ba3ee73e81) passed [push Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48056270452), [PR Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48056277602) and [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48056277466). Windows log: 2731 run, 2 skipped, zero failures; native/source/frozen/Genesis checks and artifact upload passed. [Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48056277466/artifacts/16164139557), ZIP SHA-256 3203080cd2150e25eb5ea979eade1d201e75a8dc3654cadf6a411a4bccbcbe3b matched local bytes and CRC; EXE SHA-256 192d84c9ad054ce290e58851dff548c6328094c0e167231b24d9d5b2346373d7.

New private one-use owner-side runner for already bound resume and exit observers, with strict consent, cooperative monotonic deadline and cancellation checks, unconditional termination/drain/exit observation after admission to run, including interrupted resume. Deny ambiguous cleanup; retain original handles and quarantine uncertain state at the future caller. No actual native launch, model, ledger mutation, authority or independent drain attestation. Callback identity and nonblocking behavior remain trusted-owner obligations; blocked native operations are not interrupted by this helper. Next: native exact-member fixture plus real ledger/marker integration, then consolidated release review.

Focused local harness: nine tests passed on Python 3.13 with actual latch (exact Git blob a973ba7056a21a87d6939ff4917d25ee63549c15), mocked job API and real thread ownership. Initial test import failed because module absent; no claim of full behavioral red/green. Two additional synthetic real-job-policy integration methods await hosted CI. Full checkout still DNS-blocked. E15–E17/E31/E37/E38 and H06/H07 remain partial; 0/42 formally accepted. GRI-7 In Progress. Operative #116 inspected read-only, no port; OCDSKIT pinned 6f9b86327dd0547c7ba4f234b22a1309247fcf74 BSD-3-Clause license and Python >=3.11 dependency metadata inspected; no install or benchmark. Vercel Hobby and Supabase Nexus connected, no writes/provisioning, no new dependencies, spending, commercial authority or Operative changes.
