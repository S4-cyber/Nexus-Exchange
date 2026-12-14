# Native per-plan simulated finance (H08/R08/E29/E30/E31/E32/E38/E40)

Base PR #69 a0d7681335a4ad1e12df865da0c41d7348e5b63c: both Python push
and PR suites passed (607 tests). Prior #68 Windows full preview passed.

Native finance workspace opens from an explicitly inspected obligation.
Fixed simulation preview, confirmed create, refresh and confirmed synthetic
receipt controls route to existing RuntimeGuard via exact operation names.
No actual invoice, payout, bank details or real payment reference. Revalidate
invoice scope, registration digest, note pin, receipt sequence and exact
integer-cent totals. Another obligation under the same plan cannot relabel a
saved invoice; revised evidence allows historical read but no new receipt.
Backend independently checks current evidence on writes. The window is pinned
to the inspected note chain; reopen from refreshed obligation to update it.
Invalidate preview on issue-date edits, halt/busy or error; clear stale record
on failed payment; explicit refresh required.

As-of model calendar projection independently reconstructs eligible receipts
on/before the date, excludes future-dated receipts, counts no invoice face
before assumed issue, treats the due date as not overdue until the following
calendar day, and calculates overdue amount and elapsed days. Distinguish
all-recorded hypothetical totals from date-specific totals. No aggregation
across alternative plans, cost deductions, tax, actual income, spendable
balance, real settlement, credit notes or reinvestment authorization. All
authority and actual financial flags remain false.

Ten regression methods use the real saved-plan/obligation/receivables
implementation and negative controls; source and frozen Windows GUI smoke
now exercise preview/create, partial receipt, aging, settlement and refresh
with owned synthetic data. No external calls or new dependencies, no local
checkout/test claim. Exact-head CI and Windows results required.

Next: cost-adjusted modeled cash-flow and allocation sandbox with explicit
unknown costs, no cross-scenario double counting, and independent release
consolidation. Formal main gate acceptance unchanged (0/42).


## 2026-12-02 — read-only held finance history (GRI-8)
- E19/E28/E30/E31/E32/E38; H06/H08: apply existing-only read-only SQLite connections to simulated invoice and obligation history, including both parent and child tables. Runtime list/history/find/cashflow and invoice obligation recalls use read-only mode; explicit local registration, note, invoice creation and synthetic payment remain on their existing separately confirmed write paths. No schema initialization on reads, external authority, real invoice, bank integration or new grant. The saved scenario store is unchanged; this is not cross-store atomicity or operating-system isolation.
- Exact PR #115 predecessor 71aa77256f5d0b4600fb8503364f83221311b6f7: [Python CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47000861604) (3.10/3.13) and [Windows CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47000861479) passed; Windows log reports 1699 tests run. [Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47000861479/artifacts/15670756185) unexpired and tied to that head. Independent PR review absent; consolidation deferred.
- Private red/green on exact predecessor helper: 3 focused real SQLite tests passed on Python 3.13.5; helper and focused test Python 3.10 grammar checked. Two actual-runtime/store tests written but not executed locally (checkout DNS resolution blocked); hosted CI pending. Main acceptance 0/42. Read-only Operative #116 handoff and pinned Mem0 dependency manifest reviewed; no port or dependency. No new paid services or live actions. Next: verify finance paths and independent correspondence/finance review before consolidation; integrate scoped held delivery/collection lifecycle.


## 2026-12-02 — held obligation write integrity (GRI-8)
- E16/E28/E30/E31/E32/E38, H06/H08: extend simulated invoice write-boundary approach to local obligation registration and note append. Reject unexpected main/temp triggers and temporary table/view shadows inside existing write transactions; use main-qualified reads/writes and require exact inserted row count plus reconstructed record/chain before reporting success. Preserve idempotent registration, halt rollback, separate confirmation and all false authority flags. This is local integrity hardening, not a signed contract, authenticated acceptance or OS sandbox.
- Exact predecessor PR #115 d953df9fc789574d8c4f81580c5828a543a806f6: [Python CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47008660057) 3.10/3.13 and [Windows CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47008659855) successful; Windows log reports 1704 tests run. [Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47008659855/artifacts/15671589948) unexpired and exact-head verified.
- Private red/green: four focused SQLite guard tests passed on Python 3.13, grammar checked for 3.10, exact predecessor helper hash confirmed. Two actual-store integration methods added; full checkout still blocked by GitHub DNS, so new integration execution and hosted CI pending. No independent PR reviews recorded; do not merge or accept gates. Formal main acceptance 0/42.
- Reuse: read-only Operative PR #116 at ada0ffaf72cb971b3469ca34ef097a213acb7730 handoff inspected; Mem0 pinned 8096993d69396bf97311249206915cadb2eb998f dependency manifest reviewed. No new dependencies, code port, paid services or live commercial actions. Next: exact-head hosted verification, independent correspondence/finance review, consolidated held delivery and reconciliation lifecycle.


## 2026-12-02 — fail closed on ambiguous financial history identities (GRI-8)
- E19/E28/E30/E31/E32/E38; H03/H06/H08: replace first-row financial identity selection with bounded zero-or-one lookups (SQL LIMIT 2, fetchmany(2)). Reject duplicate obligation IDs, invoice IDs, plan IDs and invoice obligation associations even if a damaged database no longer enforces uniqueness. Preserve historical-only semantics, exact scope, idempotent confirmation, halt checks, and all false external authority flags. No migration or automatic repair, no authentication guarantee.
- Exact predecessor PR #115 534fc15fc3ea9104fed28b8ea76c5500506904f2: [Python CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47016949248) 3.10/3.13 and [Windows CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47016949353) successful; Windows log reports 1710 tests run. [Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47016949353/artifacts/15678316558) unexpired and exact-head verified. No independent PR reviews; no merge.
- Four private SQLite helper tests passed following expected missing-helper import failure against exact predecessor blob; Python 3.10 grammar checked on helper and focused tests. Two actual-store damaged-schema tests added; full private integration unavailable (GitHub DNS resolution blocked), hosted verification pending. Main formal acceptance 0/42. No new dependency, paid service, external action, or Operative change. Read-only audit of Operative #116 and pinned Mem0 manifest confirmed no port needed. Next: exact-head CI, independent QA and review-stack consolidation; then held delivery/collection integration.


## 2026-12-02 — held artifact-to-collection lifecycle (GRI-8)
- E18/E28/E30/E31/E32/E34/E35/E38; H03/H06/H08: new read-only lifecycle projection connects exact retained local artifact/QA, declared acceptance/revision/rejection, optional Scout review scope, simulated invoice, and as-of modeled receipt status. The native finance workspace exposes one inline inspection action; independent re-read of obligation and invoice histories, exact selected head, and comparison against the displayed snapshot reject scope changes. No cross-database atomicity, historical note as-of reconstruction, sender authentication, independent factual QA, commercial delivery, payment, or real revenue established. No external authority or write action.
- Prior exact PR #115 head 3054d3e01e774b0c7fa2e9cfd530e7f53e7df4e8: [Python CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47024430108) Python 3.10/3.13 and [Windows CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47024430127) successful; Windows log reports 1716 tests run, including both damaged-identity actual-store tests. [Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47024430127/artifacts/15680333165) unexpired and exact-head verified. PRs #109/#110/#114 also have successful exact-head workflows; #115 independent review absent, consolidation deferred.
- Private red/green: three pure stage-classification tests passed, module/test Python 3.10 grammar checked, source/test blobs match local Git SHA-1. Runtime and GUI integration plus two actual-store regression methods added; full private checkout still blocked by GitHub DNS, so integration and hosted CI pending. Main formal acceptance remains 0/42. Reuse audit: Operative #116 handoff and pinned Mem0 dependency manifest inspected, no port or dependency. No paid services or live actions. Next: verify exact head, independent QA and consolidate; connect scoped Scout/Atlas provenance and safe correspondence into an integrated synthetic deal acceptance drill.
