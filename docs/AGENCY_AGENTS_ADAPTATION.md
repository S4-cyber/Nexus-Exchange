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
