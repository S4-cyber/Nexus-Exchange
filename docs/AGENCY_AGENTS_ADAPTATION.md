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
