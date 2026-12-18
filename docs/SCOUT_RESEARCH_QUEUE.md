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
