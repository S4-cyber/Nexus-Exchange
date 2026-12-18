# Scout evidence checks for saved and collected notices

December 17, 2026 · GRI-5 and GRI-8 · candidate for E07, E12, E14, E18, E33 and E38

The first line of a source result, Home notice or saved lead names the next
piece of evidence to check. The Opportunity archive shows the first check
and exports an ordered `research_queue` per observation. Each entry contains
a stable task name, a fixed instruction and the matching reason codes. A task
describes local research. It cannot schedule a job or change Council scores,
source permissions, owner review, eligibility or execution.

## How to interpret the queue

- Award history comes first, even if a record also includes a deadline or a
  value. Look for a separate solicitation. Never infer current demand.
- For an older observation of the same release key, reopen the newest saved
  observation before doing further work. Filtering by title cannot make an
  older record current. A local pin does not establish issuer authenticity.
- Unsupported notice types and deadline or status holds stop the queue.
  Unknown status can require verification even when closure is unconfirmed.
- For other holds, refresh incomplete or conflicting records, verify the
  deadline, compare the original, then review eligibility, scope, costs
  and owner requirements as applicable. Unrecognized codes prompt manual
  review. No codes still requires an original-source check.

For example, a stale CanadaBuys dataset takes priority over the uncertain
closing time. A TED lot needs its own deadline. Conflicting UK process IDs
require comparison with the issuer's history. The check is a snapshot.
Reopen the saved record to re-evaluate freshness. All original holds remain
available even when the queue stops early. The archive-only reason
`SUPERSEDED_ARCHIVE_OBSERVATION` leaves the original screening reasons intact.

## Integration and evidence

Ported the queue, source detail and archive work from
[PR #126](https://github.com/S4-cyber/Nexus-Exchange/pull/126) at
`af795f4bcb23a654a29b023855de8cb6e5ea11f3` onto
[60c1453](https://github.com/S4-cyber/Nexus-Exchange/commit/60c1453e3e763dfa163ce11ad438af6bf326d267).
Kept the current owner review and Windows workflow. Excluded model downloads,
benchmark workflows and unrelated tools. No new dependency or network path.
The [OCDS release schema](https://github.com/open-contracting/standard/blob/1e98b792b2d48dfc806d974b08fccc1c50df5740/schema/release-schema.json)
separates release tags, tender status, tender period and awards. Reference
only under Apache-2.0. Its documentation build includes ocdskit 1.3.0 and a
branch-based theme dependency. No installation or runtime import.

Private regression fixtures reproduced missing archive guidance, inappropriate
cost checks on superseded observations, and incomplete CanadaBuys instructions.
Independent review prompted visibility checks for secondary holds and separate
tests for missing dates and unknown status. The 16 focused checks passed.
The expanded source and desktop selection ran 142 tests with four native
display skips. All six provider adapters used owned fixtures and mock transports.
The original 18 advisory tests from #109 and #110 passed against this code.
Source review reported zero findings across 259 files. The four headless
desktop checks passed, including recovery and the 41-check Genesis lifecycle.

On Python 3.13.5, 50 local trials of 100 mixed synthetic queues took a
median 0.882 ms per batch. With 80 unfamiliar reason codes per record the
median was 6.338 ms. These measurements exclude rendering, storage and I/O.
Verify source and packaged Windows GUI checks on the successor run.
No independent release gates accepted. The register remains 0/42.

Full private regression on the final code and tests ran 3,809 occurrences
in 139.786 seconds, with 3,705 passed and 104 skipped. Local partition
verification accounted for every occurrence exactly once across four groups.
The 3,782 distinct test IDs exclude 27 previously documented repeated IDs.

## Council handoff for one saved plan

December 17, 2026 · GRI-8 · E06, E07, E12–E16, E18, E34 and E38

Open Council from a saved scenario and choose **Scout evidence**. The view
refreshes the selected plan against the existing local archive. It shows
the next check and all Scout holds, the source and notice ID, the recorded
URL, collection and evaluation times, collection page SHA-256 values and
the selected observation, profile, plan and Council fingerprints. UK records
also show the process ID and release time. A collection page can cover
multiple notices. Its digest does not show which page contained the notice.

The read-only operation uses one Scout transaction for the observation,
saved plan, evidence references and current Council assessment. It checks
the declared profile revision around the transaction. Missing or superseded
records, profile drift, an unavailable runtime or a halt withhold the result.
The desktop clears the previous display on failure. There is no automatic
refresh, network lookup, retry, ledger reservation or new approval.
The existing three-attempt rule and historical snapshots are unchanged.

A truncated collection or excluded provider needs explicit attention.
Award, closure and notice-type holds still take priority. Model assumptions
and missing reference fields remain in the Council assessment, separate
from Scout's reported blockers. Provider descriptions, titles and free-form
instructions are excluded from this view.

### Limits and verification

The desktop trusts its local runtime. Report hashes detect accidental drift.
They cannot authenticate a publisher, verify the original page bytes, detect
coordinated local rewrites or make the profile and Scout databases atomic.
Reopen the view after a change. No indication here clears a commercial hold.

The [OCDS release schema](https://github.com/open-contracting/standard/blob/1e98b792b2d48dfc806d974b08fccc1c50df5740/schema/release-schema.json)
distinguishes process ID, release ID and release date. The UK view uses
the existing archive fields. No upstream code or dependencies were added.
The frozen candidate and advisory contracts remain unchanged.

Private tests first reproduced absent inspection, then incomplete status
guidance, omitted reassessed holds and missing UK release details. All eight
new tests passed after implementation. The local integration selection ran
99 tests with one display skip. The 18 original #109 and #110 tests passed.
All four headless desktop stages passed. Source review found zero issues in
260 runtime files. Independent code review included the UK schema checks.

On Python 3.13.5, 100 read-and-format trials with a fixed synthetic plan
produced one identical view, with median 2.910 ms and maximum 6.088 ms.
The three fixture databases remained byte-identical, no Council ledger was
created and the Python network tripwire detected no attempt. The benchmark
excludes native rendering. Verify the new button on source and packaged
Windows GUI smoke runs for the successor to
[d5c0d94](https://github.com/S4-cyber/Nexus-Exchange/commit/d5c0d944c775b22ce3c0c4212714f81dd27e440f).

Full Python 3.13.5 regression ran 3,817 test occurrences in 126.484 seconds,
with 3,713 passes and 104 skips. Local group sizes 889, 969, 973 and 986
account for each occurrence once, including 27 pre-existing repeated IDs.

## Review the source of a saved quotation draft

In Operator, choose **Refresh saved drafts**, select one scoped quotation in
**Saved draft history**, then open **Scout evidence** and choose **Check
selected draft**. No supplier reentry is needed. The view shows the selected
draft fingerprint, the original notice and collection fingerprints, the
evaluation time, all current Scout holds and the next research check. Changing
the selection, refreshing history or halting clears the view. Repeat the check
for a new assessment. The view does not monitor the publisher.

The check compares the saved plan, observation and declared profile with the
same read-only inspection used in Council. The local Governor checks draft,
research and evaluation policies before and after the read. The Operator
record is reread to detect changes during inspection. The local databases do not
share an atomic transaction. Local fingerprints cannot authenticate the
source, supplier, recipient or reviewer.

A stale observation or passed deadline remains visible even when creating a
new draft would be blocked. A replaced observation, changed profile, missing
store or unpinned legacy draft cannot substitute a different source. Inspect
the current plan in Council before preparing a new draft. Local acknowledgment
does not clear these holds. No evidence is added to the quotation text and no
attempt, outgoing message or authority is created.

### Candidate evidence for GRI-8

The [preceding Windows build](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/50208365686)
verified the Council view at f2140bd. The Operator extension initially failed
six private tests for missing behavior. All seven integration cases now pass,
including a draft state change during inspection. The Operator suite passed
136 tests with one display skip. The four original advisory test files from
PRs #109 and #110 passed all 18 cases on this worktree.

Under the Python network tripwire, 100 fixed-clock reads rendered identical
text without changing any fixture files. Median read and format time was
3.806 ms and maximum was 6.458 ms, excluding native rendering. Across three
restarts, halted reads were denied and each resumed view matched Council,
including newly stale and elapsed-deadline holds. No Council ledger appeared.
Native source and packaged GUI checks exercise selection, read-only display,
clearing and subsequent local acknowledgment. Verify these on the new build.
Independent installed recovery and formal acceptance remain open.

## Check a correspondence event against Scout

In **Local correspondence**, select a saved recipient, choose **Inspect
history**, select a saved event, then choose **Scout evidence**. This also
works when reopening saved history without filling in the supplier form.
The event can be an earlier simulated reply even when the most recent entry
is a local follow-up draft.

The check ties the event and declaration fingerprints to the selected
recipient, quotation draft, thread and current head. The same draft review
used by Operator checks the plan, profile, observation and current Council
source holds. If the thread changes during review, inspect history again.
Changing the selection or halting clears the displayed review. Repeat the
check for a fresh assessment. The local stores do not share a transaction.

The report omits mailbox addresses, contact URLs, local paths and file
contents. It displays the archived notice URL without opening it.
**Compare event file** is a separate, explicit byte comparison. Neither
operation authenticates a reply or grants contact permission. No message,
Council attempt, file comparison or new history record results from reading
Scout evidence. Local Governor approval for drafting, research and evaluation
is required on entry and return.

### Event review verification

Seven tests in `tests/test_thread_scout.py` cover exact references, stale
and superseded context, changed history, authority mismatches, halt and
restored evidence. The existing Genesis correspondence recovery check now
requires the restored event to match its recipient and the fresh Council
evidence. It retains the portable report format and gate count. The native
GUI smoke exercises both read-only and editable forms.

Private Python 3.12 regression passed 48 focused cases. On Python 3.13,
100 synthetic reads under the parent Python network tripwire produced one
identical view and unchanged bytes in six databases. Median read and format
time was 8.93 ms, maximum 18.18 ms, excluding GUI rendering. Three fresh
sessions denied reads before resume. Both event views retained owner holds
and reflected elapsed time after resume. No live communications were used.

The [ERPNext quotation workflow](https://github.com/frappe/erpnext/blob/48ea14d87844fd182c9b4346abb31f75b118dabe/erpnext/buying/doctype/request_for_quotation/request_for_quotation.py)
was reviewed as a reference only. The pinned checkout uses GPLv3, requires
Python 3.14 or newer and couples supplier handling to Frappe email services.
No code or dependency was imported. Transitive dependency clearance remains
outstanding for any future adoption.

The first private run had six missing-behavior errors. All seven new
cases passed after implementation. Full Python 3.13.5 discovery ran 3,831
test occurrences with 3,727 passes and 104 skips. The original 18 cases
from advisory PRs #109 and #110 also passed. Independent review included
selection drift and restoration of the previous selection during a check.
Confirm native rendering on the Windows preview for this revision.
