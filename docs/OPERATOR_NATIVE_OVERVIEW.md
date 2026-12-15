# Native Operator history overview (E24/E25/E34)

Retain the existing single-window Operator quotation workflow and all local
review controls. The saved draft history tab now has four compact native cards,
styled by the shared neon theme: displayed saved drafts (explicitly marked when
limited), not locally acknowledged, locally acknowledged, and unpinned legacy
(a subset of displayed drafts, not an additional total). Counts refer only to
the bounded current history page, never the full archive, verified recipients,
queued external actions or revenue. The existing detail pane, local
acknowledgment, correspondence and quotation controls remain in place.

The workspace validates each row's existing plan and draft authority boundary
before calculating the summary. Duplicate draft IDs and inconsistent local
state/acknowledgment markers are rejected before populating the tree. On an
invalid refresh, error, halt or busy state the cards clear along with history.
Cards do not dispatch commands, authenticate anyone or create approvals.
No schema, permission, cadence, persistence or external behavior changes.

## Evidence (2026-12-03)
- Previous exact head 8ade652ad27eaeda3ad6c8cb31ec7093e56750b6 passed Python run 47082364248 and Windows run
  47082364208; Windows log reports 1,755 tests, successful native and packaged
  smoke checks. Unsigned Windows artifact 15706653075 belongs to that head.
- Private isolated test-first missing-module red, then three green tests under
  Python 3.13/Xvfb (counts and truncation, duplicate/inconsistent state rejection,
  native card refresh and clearing). Python 3.10 grammar parsed for helper and
  test. Published helper/test blob identities must match those tested.
- Local git ls-remote failed DNS. Integrated workspace and expanded existing
  Windows GUI smoke require hosted verification; independent QA pending.
- No approved gate from these tests; formal E01-E42 acceptance remains 0/42.
  No live action or financial custody.

## Reuse review
Read-only Operative #116 at ada0ffaf72cb971b3469ca34ef097a213acb7730:
its agent_handoff.py lacks Exchange's duplicate proof rejection and escalation
on a third incomplete PASS. Retain Exchange's stricter implementation, no port.
Reviewed OCDS toolkit d6e67adbd8ee42a9f12b3bc6cc92f6c4ddb1a17f
(BSD-3-Clause; pyproject.toml and packager.py): requires Python >=3.11,
adds ocdsmerge/jsonschema and other dependencies, registers SQLite adapter
and converter at import. No installation, code copy or benchmark; use current
bounded native adapter. No dependency or cloud change.
