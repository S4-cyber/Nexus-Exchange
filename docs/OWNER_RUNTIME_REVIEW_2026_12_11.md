# E36 / E16 / E17 / E38 — RuntimeGuard-owned local review (2026-12-11 Pacific)

Review candidate #120, exact predecessor 144fd7187b76742205a87255abac0daf9be5b4f4. Frozen #121 remains 9f006cd; formal release acceptance remains 0/42.

## Boundary

RuntimeGuard now owns a single optional OwnerReviewCoordinator in its exclusive owner-thread session. Its four local review entrypoints bind the coordinator to the fixed owner-authorization.sqlite3 path in the existing private runtime directory and sample the same actual healthy/idle revision checks used for SAM consent. There is no auto-provisioning. Ordinary owner operations discard the review session; SAM and owner review operations invalidate one another, and cross-operation reentrancy is rejected before altering an active slot. Recheck the exact coordinator slot around runtime sampling and before returning. Failed review discards the session, so a fresh authenticated login is necessary. Foreign-thread calls cannot burn the owner's preview; emergency halt still signals cancellation. Scope remains DRAFT/SIMULATE only; no new action, dispatch, network or external authority.

This conservative integration deliberately does not authenticate a person, provision an owner, wire a native login screen, or enforce a review receipt at an actual action boundary. The trusted caller must independently authenticate, derive exact displayed scope and supply fresh login observations. No new caller should use these entrypoints until that boundary is implemented. Existing offline actions retain their existing checks; no new commercial action is enabled. Private directory ACLs, database rollback protection, concurrent revocation/action admission and independent acceptance remain outstanding.

## Observed evidence

- Predecessor Windows [48917320378](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48917320378): 3206 collected, 2 skipped, 3204 passed; GUI, Genesis, fixture-process, source security and packaged self-test passed. Python [48917320397](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48917320397): 3206 collected, 86 skipped, 3120 passed on each of 3.10 and 3.13. [Push CI](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48917311809) succeeded. [Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48917320378/artifacts/16591428932) available, not downloaded.
- Full checkout blocked by DNS resolution of github.com. Private harness used exact reconstructed authorization epoch, review consent, session lifecycle, coordinator and registration consent modules (five Git blobs checked), extracted Governor Action enum, proposed runtime guard boundary methods and synthetic runtime I/O instead of actual RuntimeGuard dependencies. Nine new integration test methods errored on missing entrypoints with the mixin removed, then 9/9 passed in 0.101s with the mixin, on Python 3.13.5 and real temporary SQLite authorization stores. New mixin/test Python 3.10 syntax checked. Local test blobs 9f1f6b1c89cffdd4891498e75c9948a9573b9208 and 6ef424c5b1346ae4133af03f9bc2c0ee4a0a874f. Actual full RuntimeGuard integration and regression are pending hosted CI; the synthetic run is not full runtime verification.
- Read-only Operative #116, Exchange #2/#109/#110, pinned agency-agents MIT license and pinned Mem0 manifest inspected; no upstream code imported. No external dependency added, no provisioning or external calls/spending. Superpowers skill list empty; Vercel linked Hobby projects and healthy Supabase Nexus observed, not modified. Codex Security reports credits_exhausted and no environments. Next: independently authenticated native owner identity, exact-scope derivation and atomic local admission/revocation design, owner-machine drill and independent review.

## 2026-12-15 — passphrase review store continuity (E16/E17/E19/E36/E38)

Frozen main-target #123 at c73fdac remains unchanged. Its [Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49558906898) and [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49558906762) jobs succeeded; Windows ran 3596 methods, 3593 passed and 3 skipped, and packaged five-stage checks and upload succeeded. Merge checkout 74e42807868151248883f2d98e0dd05aff1effe4 has zero changed paths relative to pinned head; logged checkout tree dd11d6c400ab5325909e1fde4f8df06f6ad73db9. [Unsigned artifact](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49558906762/artifacts/16888531907), metadata ZIP SHA-256 14b93d90effeec9aa7cd6b47a12d11a296cb038b3f7c2d1f52682a76be85bdeb; not independently downloaded here. Full main PR inventory is 853 paths, not a complete semantic review.

Private passphrase-to-review now samples both fixed authorization/credential store identities before and after verification and on every retained identity observation, with a final sample after session start. Reuses existing path shape, sidecar preflight and device/file-index observations rather than introducing an authenticator. Observed byte-identical replacement denies and burns the current review instead of silently relabeling a login. The callback retains opaque login and file identities, never the secret. No external action or dispatch authority, no UI enrollment, ACL changes, effective ACL proof, atomic cross-store snapshot, in-place rollback protection, or defense against an adversarial privileged filesystem writer. Changes after the final observation may remain undetected. Trusted callback path remains unchanged. Native Windows regression and latency remain to be measured.

Private exact predecessor runtime module blob 44757ded1f576666b33e4a9bb63553c9aa5dc74c reconstructed locally. Three focused fixture methods: baseline four failing subcases (replacement of each file during verification or after prepare); corrected 3/3 passed with actual file replacement and stand-in epoch, passphrase, coordinator and observation boundaries. Modified runtime blob 7bde50f5d660b5ec4807a395249efcd24dad450d, Python 3.10 grammar checked. Two integrated methods using real SQLite and passphrase checks authored; full checkout DNS blocked and hosted successor integration not yet observed. No additional dependencies or source modules. Independent review, native protected owner enrollment/recovery and acceptance pending; 0/42 accepted.

## 2026-12-17 — Saved quotation and evidence review (GRI-8, E16/E17/E25/E36/E38, H03/H06/H08)

The private runtime can now match the exact saved quotation, proposed recipient
and selected supporting file in one owner session. A separate Operator file
comparison still invalidates pending consent. This path keeps ownership of
the review throughout the comparison. The desktop has no new login control.
Do not enable one until trusted provisioning and recovery have been reviewed.

1. A trusted controller must obtain an owner session and an explicit local file
   selection. Call `_prepare_evidence_rfq_review` with the exact plan, draft and
   recipient IDs, the selected absolute file path and literal `selected=True`.
2. Display the complete returned text verbatim, including the SHA-256 and
   byte count. Require a separate explicit confirmation. Keep the token local
   and cancel the review on selection changes or dismissal by logging out.
3. Call `_confirm_evidence_rfq_review` once with that token, the selection,
   the same IDs, `selected=True` and `confirmed=True`. A failed review discards the session.
   Generic, saved-only and evidence reviews cannot consume each other's tokens.

The runtime checks the local draft policy and live owner session, reads the
saved records and fingerprints the selected file under the local research
policy before and after preparing or consuming consent. A successful review
therefore requires four bounded reads of a nonempty file of at most 16 MiB.
The review binds bytes, so an identical copy can match. It retains neither
path nor file contents. This is a set of observations, with no atomic guarantee
against changes after the last check. The result records historical agreement
only. It grants no recipient verification, outreach, acknowledgment or dispatch.

The predecessor [8a257f4](https://github.com/S4-cyber/Nexus-Exchange/commit/8a257f4c88a3a0a35fad5038dfe7cd4e43eb2a7e)
passed [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50164010683)
and [Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50164010746).
In the private checkout, eight initial tests failed on missing endpoints.
A further policy test caught an inconsistent Governor decision reaching file
access. The revised implementation passed 85 focused tests including 11 new
cases and a synthetic login through the real local passphrase store. Independent
review then identified a revocation window during rendering. Two additional
tests reproduced a file read after revocation. The runtime now checks the
session again immediately before each fingerprint operation. The
early source checks and four headless desktop smokes passed. Hosted evidence
belongs to the specific successor commit. Formal release acceptance stays 0/42.

Next, demonstrate the same review with independently validated desktop identity
and protected enrollment on Windows. Keep it disconnected from external actions.

## 2026-12-17 — Restored owner review in the desktop self-test

GRI-8 / GRI-10 · E16, E17, E25, E36, E38–E40 · H06–H08 · candidate only

Run `python desktop.py --genesis-self-test` in a source checkout. The Windows
preview workflow runs this same stage against the packaged executable with the
expected source digest. It now completes the following extra checks after the
simulated ledger settles in the restored workspace.

1. Create a fresh disposable legacy passphrase and role store inside the owned
   temporary restore. The login uses real local passphrase verification. The
   caller cannot select a directory, identity, passphrase or evidence file.
2. Refuse review without login. Compare the complete historical quotation and
   evidence reference with the expected text. Allow one explicit local match,
   reject replay, omit confirmation on a new preview and reject its reuse.
   Reject the simulated reply when substituted for the selected evidence.
3. Halt with another preview pending. Reject confirmation both during halt and
   after resume. Revoke the final session between preview and confirmation.
   Require denial and a disabled role. Check that all three correspondence
   databases retain identical bytes. Remove the temporary workspace on exit.

The portable Genesis v2 report still has 41 checks. It carries no login data
or new owner assertion. Require the desktop stage's successful exit **and**
the reviewed source revision when attributing this drill to a build. Earlier
v3 archives can have the same Genesis digest without running these controls.
This simulation provides no human authentication, protected enrollment,
recipient verification, contact permission, dispatch or release approval.

On the private checkout based on [9c76c02](https://github.com/S4-cyber/Nexus-Exchange/commit/9c76c02f6f717b830b83719e35daafaa2f1bd810),
the four first tests failed for the absent entry point. Further tests exposed
missing resume coverage and two gaps identified by independent review in
login flags and omitted confirmation. All six focused tests passed after
correction. Python 3.13.5 ran 3,770 tests in 127.985 seconds, with 3,666
passing and 104 skipped. All four headless desktop stages passed. The source
tripwires reported zero findings across 258 files. The 18 original tests in
the four advisory test files from [#109](https://github.com/S4-cyber/Nexus-Exchange/commit/3a23cd7719dbad0814c5d338f45ef200a635c635)
and [#110](https://github.com/S4-cyber/Nexus-Exchange/commit/825d1f991ac673221da8fea2851b2e74fda13976)
also passed against current code and fixture helpers. This checks behavior
without replacing newer modules or certifying either entire branch.

Formal acceptance remains 0/42. Check the exact successor Windows job,
source parity and archive pins separately. Trusted desktop identity, protected
owner recovery and independent installed validation remain open.
