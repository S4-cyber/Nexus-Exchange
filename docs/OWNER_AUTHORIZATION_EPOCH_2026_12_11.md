# Owner authorization epoch — 2026-12-11

E36/E19/E31/E38, H03/H06/H07, GRI-8. Review-only successor of 476c58552695479bf87b6fc97caddf27a74baa65 on PR #120. Frozen PR #121 is independent. Formal main acceptance remains 0/42.

## Boundary

OwnerAuthorizationEpoch is a dedicated, local SQLite state component for one opaque owner subject and monotonically increasing authorization generation. Initial provisioning is explicit, exclusive and disabled; ordinary reads/changes never create missing state. Changes require exact expected generation and a real role transition, serialize through BEGIN IMMEDIATE, commit with FULL synchronous, and reject extra schema, missing/invalid rows and stale concurrent writes. Reserve the last generation for revocation; do not wrap. Store no credential, session token or personal identity data. Require a private directory and trusted coordinator. Windows directory ACLs remain the deployer's responsibility. The component cannot detect replacement, rollback or coordinated modification of trusted storage. It is not an identity provider and its snapshot cannot authorize dispatch.

## Evidence

- Exact predecessor Windows run 48894654707: 3182 tests, 3180 passed, 2 skipped, zero failures; GUI, Genesis, fixture, source-security and packaged self-test successful. Python PR run 48894654690: 3182 tests on each of Python 3.10 and 3.13, 3096 passed, 86 skipped. Push run 48894645054 succeeded.
- Local red: missing module loader error. Initial six tests passed; review added exhaustion/revocation and mutation-trigger cases and closed test connections explicitly for Windows. Final eight methods passed in 0.103s on Python 3.13, real temporary disk databases; Python 3.10 grammar checked. Full checkout blocked by github.com DNS. Successor hosted regression and independent review pending.
- Operative PR #116 at ada0ffaf72cb971b3469ca34ef097a213acb7730 inspected read-only, along with Exchange #2 and agency-agents MIT license at 8ae6164602c95ca78828b148b9052460ee426885. No code ported: reference counting is not authenticated evidence. Mem0 8096993d69396bf97311249206915cadb2eb998f manifest still requires model/vector store/telemetry and transitive audit; no dependency installed.
- Vercel Hobby and Supabase healthy Nexus project observed read-only. Skills catalogue empty. No cloud writes, extra spending or live actions.

## Next integration

Bind the current enabled generation to OwnerAdmission using independently verified fresh owner identity and RuntimeGuard's exclusive owner/idle/halt state. Enforce trusted provisioning and role transitions; do not expose change or initialize to an agent/UI assertion. Test actual owner login, runtime restart, concurrent revocation and exact displayed scope; ensure admission and revocation are serialized at the action boundary. Do not silently reprovision a deleted database; recovery must be separately authenticated. This standalone component is not wired into the application or existing consent path yet. External outreach, offers, signatures, payments, regulated brokerage, commitments, custody and inventory remain disabled. E36 remains pending.
