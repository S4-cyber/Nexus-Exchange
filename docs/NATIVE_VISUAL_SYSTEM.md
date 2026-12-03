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
