# Native local correspondence oversight (E25/E34, H08)

Inspecting an exact saved recipient's already validated local thread displays four
compact cards: local event count, simulated reply count, local follow-up record
count, and whether a follow-up record occurs after the latest simulated reply.
An absent thread differs from an empty saved thread; full 32-event capacity is
explicit. These are historical declarations and not a readiness verdict,
delivery record, authenticated reply, obligation, approval or permission.
The complete controller scope and hash-chain validation remains mandatory.
The projection adds no I/O, persistence or action dispatch. Changing recipient
selection (including a programmatic StringVar change), form, event kind, or
preview clears the overview with the existing invalidation path; halt and
guarded errors also clear it. The shared black/green/purple style is retained.

## Evidence, 2026-12-03
- Exact previous #115 head e8f7acac06de072ccd0d952092ebfa6a6ab135eb passed Python run 47092878905 and Windows
  run 47092879169. Windows job 144206141576 reports 1,758 tests and OK,
  including three Operator overview tests, native GUI/fixture/Genesis,
  source security, executable self-test and upload. Unsigned preview artifact
  15711147657 belongs to that previous head.
- Private missing-module red followed by four passing isolated tests under
  Python 3.13.5/Xvfb, including native mapped/clear/error behavior, absent
  versus empty, event chronology, full capacity and invalid projection.
  Helper/test parse as Python 3.10 grammar. Exact published blob identity
  checked. Full checkout GitHub DNS failure prevents full local regression;
  integrated GUI smoke now checks readback and selection clearing, pending CI.
- Operative #116 at ada0ffaf72cb971b3469ca34ef097a213acb7730 inspected
  read-only; retain Exchange duplicate-proof rejection and final-attempt
  escalation, no reuse or changes. OCDS toolkit d6e67adbd8ee42a9f12b3bc6cc92f6c4ddb1a17f
  BSD-3-Clause license, manifest and packager inspected: requires Python
  >=3.11, additional dependencies, global SQLite adapter/converter registration.
  No import, installation, benchmark or copied source. Vercel teams and
  Supabase projects empty; skill registry empty. No new spending/resources.
- Independent review and integrated visual/owner acceptance remain outstanding.
  All formal E01–E42 gates remain 0/42 accepted. No live commercial action.

## 2026-12-17 — Compare a file against one saved event

GRI-8 and GRI-10 · E16/E17/E25/E31/E32/E38/E40 · H03/H06/H07/H08

In Operator, select an existing quotation and open **Local correspondence**.
Leave the supplier form blank for read-only access. Choose the saved recipient,
click **Inspect history**, then select a **Saved event** by sequence, kind and
recorded time. Choose **Compare event file…** and select an original local file
or an identical copy. **Compare evidence…** remains the separate check for the
recipient declaration.

The result shows both SHA-256 values and sizes, the event identifier, the
inspected thread head, recipient and draft. It never displays the chosen path
or document contents. A mismatch is a reason to locate the original file.
A match establishes byte agreement only. It cannot authenticate a reply,
verify delivery, grant permission to contact anyone or authorize an action.

The runtime requires an explicit selection and an offline Governor decision.
It reconstructs the bounded history before reading the file and compares
the saved draft, recipient and entire thread again afterward. A stale head,
missing event, changed selection, halt or changed history withholds the result.
Inspect again after an append. These observations cannot rule out changes
after the last read. The ordinary evidence limits apply, 1 byte to 16 MiB.
No new database, file copy, external adapter or dispatch path is introduced.

The restored Genesis exercise now compares the simulated reply and an
unrelated file against the saved reply event. The portable 41-check format
stays unchanged. Require the exact source revision and successful desktop
smoke stage when assessing builds. Windows GUI smoke covers both the active
form and read-only reopen.

### Private verification

- The original checkout at [d857a98](https://github.com/S4-cyber/Nexus-Exchange/commit/d857a98b7fcc238af95a09e78e45671c4a987fe6)
  lacked the thread operation. Negative controls subsequently reproduced
  acceptance of wrong thread identity or an unexpected contact permission
  flag in the diagnostic. Both now fail closed. The 25 recipient and event
  tests pass, including append during comparison and cancellation. Independent
  review confirmed the fixes. All four headless desktop stages passed.
- Python 3.13.5, 32 synthetic events, ten local comparisons per file during
  regression. The first event (15 bytes) took 4.13 ms median, the last
  (16 MiB) took 18.75 ms median. All three correspondence databases retained
  identical bytes. These timings describe this Linux checkout only.
- The [OCDS 1.1 Document schema](https://github.com/open-contracting/standard/blob/1e98b792b2d48dfc806d974b08fccc1c50df5740/schema/release-schema.json)
  distinguishes document identity, URL and publication metadata. None is a
  substitute for a saved byte reference. Reviewed the Apache-2.0 license and
  documentation requirements. No code or dependency was imported.
- The final private suite ran 3,781 tests in 112.448 seconds, 3,677 passed
  and 104 skipped. The original 18 tests from the four advisory test files
  on #109 and #110 also passed. Source checks found zero issues in 258 files.
  Local GUI testing was unavailable because the display server could not open
  a socket. Verify the successor Windows run and archive separately.
  Trusted desktop login, installed recovery validation and independent
  release review remain open. Formal acceptance remains 0/42.
