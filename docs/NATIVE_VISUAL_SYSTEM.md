# Native visual design system — owner-directed L4/E33–E34

The application remains the existing Python 3.10-compatible native desktop, not a
web mockup or a new parallel UI. Preserve single-window navigation, source scope,
keyboard operation, the global emergency halt, existing policy and data paths.

## Shared palette
| Role | Token |
|---|---|
| near-black background | #050508 |
| primary green | #7CFF8A |
| long-form readable green | #B6FFC0 |
| muted status text | #95B2A0 |
| panel | #0B0C11 |
| card | #111019 |
| bright purple dividers | #B86CFF |
| structural purple edge | #9B4DFF |
| selected surface | #28143F |

Use purple for structure and selection, not an eligibility verdict. Reserve layered
green glow for short headings; dense lists remain crisp. The new source heading is
drawn with a dark-green outer halo, black outline, and green core. This is discrete
Tk text layering, not a Gaussian-blur renderer. Six fixed local line icons and
rounded nine-slice card borders are generated without external images/fonts.
Retain native ttk.Button command, disabled, focus and keyboard behavior. Selected
source cards remain visually identified after refresh; Back removes the selection.
Counts remain retained historical findings, not verified open jobs.

## Verification and next work
Previous exact #115 head 2093f15d229c2532e209aace5612d0e99253f51d passed Python run 47050727094 and Windows run
47050727125 (1,740 tests run; scheduled native repeat and packaged Genesis succeeded;
unsigned artifact 15693315692). Local test-first missing-module red and dashboard
integration red followed by five passing isolated tests (four real Tk/Xvfb checks
at 800x550 and one palette-contrast check), using exact predecessor source dashboard
and activity panel, with a transcribed activity-state constant. The new helper,
tests and dashboard passed Python 3.10 grammar parsing; their published blobs
must match the locally verified versions. Full local checkout DNS failed; the
shared theme and actual Windows desktop smoke require hosted CI. No independent
QA, visual screenshot approval or small-screen/high-DPI acceptance claimed.
Continue compact Council/Operator and approval views and source-filtered Matrix
rather than adding duplicate navigation or popups. No external services, new
dependencies, live authority, or commercial behavior changed. E01–E42 acceptance
remains 0/42.


## 2026-12-03 — source tile reflow and consolidation checkpoint (L0/L4, E33–E34/E38/E40)
Exact #115 predecessor 3f7dee467f74fc145c51248a5f4f8c7243096044 passed [Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47055759233) (3.10/3.13 jobs) and [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47055759227) (1,745 tests run; all five neon tests, source GUI/Genesis, packaging and artifact upload successful). [Unsigned Windows preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47055759227/artifacts/15695630181) includes the neon theme. No independent review recorded. Git compare confirms #112 and #113 heads are ancestors of #115 (zero behind); #109 and #110 remain diverged (5 behind each), requiring content comparison, not blind merge or closure.

Adaptive source tile columns measure actual native requested width plus padding and switch among 3/2/1 columns without recreating widgets, changing selection, triggering commands, or changing source count semantics. Three isolated tests passed in local Python 3.13/Xvfb after missing-module red; tested boundaries, resize round trip, mapped widths, selected state, callback, ability to refocus and changed text width without resize. Xvfb lost window focus on geometry change even without a column change; the tests verify ability to regain focus, not guaranteed OS focus persistence. The actual neon-dashboard integration assertion and complete native/frozen build await CI. Full checkout still DNS-blocked. Python 3.10 grammar checked for helper and isolated tests. No claim of entire application fitting on an arbitrarily narrow or short screen. Remaining: real desktop high-DPI and minimum-size review, independent consolidation QA, owner-machine soak and compact Council/Operator approval oversight. E01–E42 accepted 0/42.

Read-only reference review: [ocdskit d6e67ad](https://github.com/open-contracting/ocdskit/tree/d6e67adbd8ee42a9f12b3bc6cc92f6c4ddb1a17f) manifest declares BSD-3-Clause, v1.7.0, Python >=3.11, setuptools >=77 and six runtime dependencies including jsonschema and ocdsmerge. Not compatible with core 3.10 as a direct dependency; do not import or install. Future optional isolated validation requires full source/license/security review and benchmark. No dependency or provider changes. Operative #116 inspected read-only, no code port. Vercel teams and Supabase projects empty; no provisioning.
