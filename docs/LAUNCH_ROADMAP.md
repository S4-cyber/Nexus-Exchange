# Consolidated launch roadmap — 2026-12-02 Pacific

This is the dependency-ordered launch plan for Nexus Exchange, not Nexus Operative. The authoritative acceptance register is ROADMAP.md (E01–E42, binary gates). Formal accepted main gates remain **0/42**. No gate is accepted from test counts alone. Historical review-candidate evidence is not production authority.

## Baseline and evidence

- Consolidated desktop PR [#114](https://github.com/S4-cyber/Nexus-Exchange/pull/114), head e3158021449857462a08f61fcefb27d50ceff207: [Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/46933434360) and [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/46933434364) successful.
- Operator PR [#115](https://github.com/S4-cyber/Nexus-Exchange/pull/115), inspected head 03db8d973d82762fc8990f9819b4288b21aacecb, 11 commits ahead of #114: [Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47032418163) successful; [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47032418165) ran 1721 unit tests successfully but native GUI self-test failed (missing sim_lifecycle route; packaging skipped). The prior successful unsigned preview is [3054d3e artifact](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47024430127/artifacts/15680333165).
- Council PRs #109 and #110: exact inspected heads 3a23cd7719dbad0814c5d338f45ef200a635c635 and 825d1f991ac673221da8fea2851b2e74fda13976 both have successful Python and Windows runs. Reconcile by code/evidence comparison; do not wholesale merge superseded branches.
- #115 has no recorded independent review. Keep review branches unmerged until exact-head CI and independent QA. Do not interrupt active CI or weaken permissions.
- Recent milestones: Scout retained source provenance; Atlas corporate evidence and scoped supplier matching; Council persistent scenario comparison and economic evidence; Diplomat held inquiry preview, recipient/thread selection and event provenance; Governor explicit approvals and halt; Operator local artifact QA, obligations and simulated invoice/receipt/cash-flow history. Latest artifact-to-collection projection requires GUI regression recovery.

## Launch sequence (not a calendar promise)

| Phase | Gates / coordination | Required work and exit evidence |
|---|---|---|
| L0 Stabilize and consolidate | E01–E04, E37–E40; GRI-5/6/9/10 | Recover native GUI dispatch, complete exact-head CI, review branch ancestry and duplicate code, independent QA; reproducible checkout and test command; consolidated candidate with no outstanding blocking regressions. |
| L1 Research and memory | E05–E12, E18–E21, E23; GRI-8 | Verify schema, provenance, deduplication, deadlines, source terms, rate limits and freshness; provider-by-provider authorized read-only pilot; migration/retention/access tests; buyer/supplier evidence and licensing holds. Property intelligence stays gated until validated. |
| L2 Evaluation and control | E13–E17, E22, E36; GRI-7/8/9 | Deterministic Council reason codes, bounded three-attempt escalation, independently verified references and economic sensitivity; authenticated scoped approvals, least privilege, durable halt/restart and replay prevention. Synthetic model output never grants authority. |
| L3 Commercial sandbox | E24–E32; GRI-8 | One end-to-end owned synthetic opportunity through qualification, Council evaluation, draft-only inquiry, local recipient/thread record, allowed document/artifact generation, independent QA, simulated acceptance, obligation, invoice, receipt and reconciliation. Test duplicate/replay, changed evidence, halt/resume, failure rollback and isolation; no real delivery or external action. |
| L4 Usable oversight and release | E33–E40; GRI-5/6/9/10 | One Engage control and searchable Home/Reports; consolidated tasks, uncertainty, approvals and simulated vs actual metrics; owner-machine UX and sustained-run tests; independent security/dependency/secret review; signed or explicitly disclosed unsigned installer, verified artifact and clean install/upgrade/backup/restore/rollback drill. Authorized preview only; do not require cloud for local desktop. |
| L5 Release candidate and legal readiness | E41–E42; GRI-9/10 | Independent commercial/legal and security reviews; documented source/recipient authorization, licensing, privacy, operating limits, incident response and final gate evidence; owner acceptance; versioned reproducible release. Live external actions remain OFF at this release boundary. |
| L6 Separately authorized limited live pilot | Post-E42 capability approvals (not extra denominator) | Choose one lawful low-risk digital service with zero pre-payment exposure where practical; individually authorize source, counterparty, contact, offer, delivery and payment workflows; verify accounts, applicable licenses, authority, spend limits, audit logs, rollback/escalation and actual settlement through approved providers. Never hold third-party funds or inventory. Scale only after independently reconciled evidence and consent. |

L0 is the immediate critical path. Freeze nonessential feature additions during stabilization and end-to-end acceptance; use existing PRs, not new stacks without necessity. L1/L2 evidence collection and release planning may be parallel where isolated. L3 is the product demonstration milestone. L4/L5 distinguish a verified research/simulation product from a commercial pilot. There is no guaranteed launch date or revenue.

## Definition of useful autonomous operation

Engage starts permitted local discovery, deduplication, ranking, evidence tasks and draft preparation automatically. Home/Reports continuously shows what is running, completed, held, and why, with source provenance, uncertainty and an approval queue. The owner supplies only necessary consent/credentials/constraints. External actions are never triggered by agent votes, modeled profitability or a generic Engage button. At most three attempts for bounded advisory work; failures escalate and do not silently retry commitments.

## Current external blockers and choices

- Fresh local Git checkout failed DNS resolution; private isolated Python tests possible, full integration relies on hosted CI until approved executable workspace available. Independent QA required, not self-approval.
- Vercel returned no teams, Supabase no projects. Keep local SQLite and native Windows; do not provision merely to use plugins. Cloud worker and tenant authorization are optional separately approved deployment work.
- Superpowers debugging/TDD/verification skills available and used this cycle; no independent subagent reviewer was executed. Codex Security free admission not rechecked this cycle; prior exhausted-credit status not security clearance. Use audited free local/GitHub checks and independent review before release.
- Operative #116 read-only PR design and Exchange agency-adaptation/H01–H08 docs reviewed; pinned Mem0 8096993d69396bf97311249206915cadb2eb998f manifest includes model/vector/telemetry dependencies; no import or install. No new dependencies or paid resources.
- Owner decisions before L6: approved legal business/service scope, applicable licensing, authorized source/provider accounts, verified recipient identity, consent and budgets. Do not put credentials or real contact data in repository.


## Owner-directed interface simplification (2026-12-02)
L4/E33–E34: Home becomes a low-input cockpit: Engage and halt stay prominent, source tiles show bounded retained findings and recorded search state, one source-specific list and one selected detail pane replace the combined findings wall. Reports retains the full technical log. Keep USAspending historical awards distinct; never equate retained notices with authenticated open procurements. Source-specific saved history opens in the same native workspace; put advanced actions into menus. Next: compact status/approval cards for Council and Operator, source-filtered Matrix, persistent scope/selection and small-screen/keyboard acceptance. Continue L0 consolidation and L3 end-to-end synthetic transaction; do not mark release gates complete from UI work alone.

## Genesis executable acceptance (2026-12-02 Pacific)
E32/E38/E40 (L3/L4), H08, GRI-8/GRI-10. PR #115 head 4f0f9357efcda3eef07af27744baff63d22c9154 had successful Scout run 47042305274 (1,728 tests collected on each Linux Python 3.10 and 3.13, 34 skips each) and Windows run 47042305220 (1,728 collected; source and packaged GUI, fixture-process and Genesis smoke steps succeeded; tested merge checkout 7b92be2f684777d684adc7d9a937d9b40e46adb4). The 37 ordered synthetic checks include archived source provenance, Council review, local correspondence, exact CSV output, duplicate/overpayment denial, halt, restart, and simulated settlement. Artifact 15689326127 is an unsigned portable preview, not a release. Its source Genesis digest was 55e3ff06e12b0b5c9a5ab110e744c0cc9b7f28a371f14dc2d467d83420af9709. Previously the frozen CLI accepted only mode and authority flags; the strengthened CLI validates the whole diagnostic schema/check sequence and the Windows workflow additionally requires the packaged diagnostic digest to match the source bundle's digest before upload. New regression test covers missing steps, nonzero external requests, authority escalation, wrong financial result, malformed and mismatched digest. New head CI pending; local full execution blocked by GitHub DNS. No new dependency, provider, live action or spending. Independent QA, owner-machine test, one-Engage orchestration beyond the bounded fixture, and legal/live authorization remain outstanding. Formal accepted main gates 0/42.

Owner preview instructions: download the artifact from the verified Windows workflow, extract it, verify its EXE SHA-256 against the trusted run metadata, and in PowerShell run:

```powershell
$expected = (Get-Content -Raw .\GENESIS.json | ConvertFrom-Json).report_sha256
$p = Start-Process -FilePath .\NexusExchange.exe -ArgumentList '--genesis-self-test' -Wait -PassThru
$p.ExitCode
```

For the strengthened build once its own CI succeeds, replace the argument list with `@('--genesis-self-test', "--genesis-expected-sha256=$expected")`. Exit code zero means the owned fixture passed (and, when pinned, matches the source result); it does not validate live procurement or actual receipts. Do not bypass Windows trust warnings or install an untrusted unsigned executable.


## Repeatable acceptance drill (L3/L4)
See [LAUNCH_ACCEPTANCE.md](LAUNCH_ACCEPTANCE.md) for the test command and Windows verification instructions. Prior exact head 9e9af9804ae0976b9f2d3a31f8b1d985bee32960 passed both hosted workflows and executable/source Genesis parity. Added release-oriented integration checks for autonomous repeat cycles, source/dashboard/archive identity, actual work output, cancellation, local Genesis proof under a test-only network tripwire and exact settled lifecycle scope. Local tripwire controls passed; full new integration and independent QA remain outstanding. Do not claim live settlement or universal autonomy from these fixtures. Preserve L0 consolidation and E01–E42 acceptance register.


## Sustained recurring execution (L2/L3/L4)
Prior exact head 1d73819ef54d62f2ff896aa4c3887eba32a7b59d passed both workflows, including all new offline launch tests and packaged Genesis parity. Add a single-pending, generation-checked desktop timer and exercise a second real scheduled Scout cycle in the native GUI smoke, preserving its production hourly cadence and halt semantics. Six focused timer tests passed privately, including 1000 accelerated re-arms with duplicate delivery. Full native repeat and packaging await CI; do not conflate callback stress testing with a sustained real-provider run. Next: verify exact head, independent consolidation, owner-machine soak with approved sources and compact task/approval oversight. E01–E42 denominator unchanged.


## Native visual refinement (L4)
Owner directs sleek black background, vivid green text with black outline and restrained outer halo, bright purple section boundaries and rounded card silhouettes plus angular internal trim. See [NATIVE_VISUAL_SYSTEM.md](NATIVE_VISUAL_SYSTEM.md). Prior exact head 2093f15d229c2532e209aace5612d0e99253f51d has green Python/Windows CI and scheduled repeat acceptance. New visual helper, source-card icons/selection, shared palette and structural theme are candidate changes; five isolated local tests passed, complete GUI and visual acceptance pending. Continue compact evidence/approval drill-down and single-window interaction, maintain source count semantics and all no-authority restrictions. E01–E42 remain authoritative.
