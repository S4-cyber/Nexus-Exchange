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
| [ ] | E38 | P — 2681 collected, 2 skipped, zero failures in prior Windows run; sustained workload and independent failure injection |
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
