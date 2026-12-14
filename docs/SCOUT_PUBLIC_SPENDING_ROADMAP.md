# Scout public spending and commercial intelligence roadmap

Owner direction, 2026-12-04. This is a review-only roadmap addendum and a source
registry for development, not an active connector or authority grant. Preserve
independent releases, existing safety gates, owner authorization and no-cost
defaults. Use only lawful public or explicitly authorized access. Scores are
engineering judgments (1 low to 5 essential), not empirical trading alpha,
probability of winning work, or source coverage. Proposed cadences are upper
planning targets subject to source rules, cached shared request budgets and
explicit local engagement; no new network calls at application startup.

## Prioritization
The adjacent JSON registry lists 16 reviewed official source families with
separate Operative and Exchange priorities, access requirements, cadence,
limitations and adoption status. Highest priorities first: USAspending,
SEC, SAM contract awards/opportunities, GSA forecasts, public defense
announcements and GAO protests. For Exchange also prioritize SubNet and GSA
subcontracting plus CSL screening before eligible transaction review. For
Operative prioritize ALFRED point-in-time vintages alongside SEC. Sources with
API maintenance, authentication, unclear transport or licensing remain gated.
No scraping around login, throttling, robots or unavailable APIs.

## Source model and local learning
Use distinct events: forecast, sources sought, solicitation, amendment, award
notice, prime award, task order, modification, deobligation, subaward,
termination/correction, protest/decision, and assistance award. Do not imply a
lifecycle relationship absent an authoritative identifier. Normalize source
record ID, awarding/funding agency, award/parent ID, UEI and parent UEI when
available, NAICS/PSC, action date, period of performance, source publication
timestamp when actually supplied, retrieval time, first observed time,
revision time, source URL and payload hash. Record query coverage, pages,
source latency, status, schema version and missing fields. Never invent
publication times. Cache bounded overlapping incremental windows plus periodic
reconciliation for late records, corrections and cancellations; store versions
rather than silently overwrite. Do not sum prime + subaward or announcement +
transaction duplicates; link related observations and preserve distinct amounts
with decimal USD semantics. Ceilings, obligated amounts (including negatives),
outlays, estimates, and recognized issuer revenue are distinct. Defense contract,
subcontract and File C display may lag 90 days; signed date is not a signal date.
Sources derived from the same upstream system are not independent confirmation.

Cross-project exchange: share validated public evidence schemas and nonprivate
records only through separately approved, versioned and content-hashed exports;
keep private accounts, credentials, leads and business strategy isolated.
Retain encrypted local history with owner-controlled keys, retention limits,
bounded storage, recovery tests, audit records and no raw personal contacts.
Treat descriptions, notices and attachments as untrusted data, never agent
instructions. No automatic tool/command execution from text. No cloud sync
until scope, access, encryption and cost are approved.

## Implementation acceptance sequence
S01 Registry and official access/terms review (this proposal).
S02 Fixture-based USAspending search and update/transaction normalizers with
strict schemas, deterministic IDs, decimal arithmetic, negative adjustments,
bounded page/byte/time limits, stop/halt, retry and durable budget tests.
Reuse Exchange's existing read-only prime-award adapter design at pinned
commit 8dc0a9e35f790a60f8cbc3d379267eb3d0a4b696; no blind code import.
S03 Live bounded public-source schema pilot with explicit scope; record exact
query, timestamps and observed output, stop on schema error, 429, or ambiguity.
S04 Durable revision-aware local store; atomic checkpoint, dedup, restart,
encryption, retention and partial/failing-source handling tests.
S05 SEC entity crosswalk: UEI/legal entity -> parent -> CIK -> ticker with
effective date, cited evidence and ambiguity hold; no fuzzy name-only match.
SEC ticker data is a candidate index, not authoritative parent linkage.
S06 Independent official notice/status/forecast/protest correlation, separate
assistance lane; verify opportunity eligibility against actual current notice.
S07 Role-specific Council research projections, provenance, missing-source
holds, and bounded local-memory learning; no execution authority.
S08 Offline historical and forward tests, as-of first-known snapshots, leakage
checks, negative controls, costs, stale sources, duplicate corrections, and
measured incremental value vs baseline. Never use revised future information.
S09 Optional read-only Scout dashboard: source counts, last successful check,
partial/error/stale status, latest meaningful changes, clickable source evidence,
filters, no duplicate notifications. Enable live polling only after independent
review, test evidence and owner-approved configuration.
No gates accepted, release version change, live polling or trading enabled by
this roadmap. Existing development branches and workflows stay intact.

## Official references
- https://api.usaspending.gov/docs/endpoints
- https://www.usaspending.gov/explorer/object_class (DoD delay notice)
- https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data
- https://sam.gov/fpds (FPDS public search transition)
- https://fred.stlouisfed.org/docs/api/fred/realtime_period.html
See registry for remaining source documentation. API status and limits require
rechecking during adapter acceptance.

## Exchange-specific discovery lane
Extend existing nexus_exchange/usaspending_search.py and SEC research
foundation, which already retain prime-award identity and performance
dates with bounded owner-approved queries. Current prime-award projection
deliberately omits amounts and does not establish live demand. Preserve that
boundary; build a separate transaction/research projection rather than
changing compensation assumptions. Forecast-to-solicitation-to-award and
prime-to-subaward correlations may identify likely buyers, expiring work,
incumbents, and verified active subcontract demand. Read actual solicitation,
amendments and flow-down requirements for qualifications, deadlines,
set-asides, licensing, scope, delivery, cash needs and compensation evidence.
An awarded contract is not an open bid; a forecast is not a commitment;
an expiring award is not guaranteed to recompete. Keep grants separate.
No outreach, bids, regulated brokerage, award-contingent commission
assumption, signatures, money movement or qualification claims without
appropriate independent evidence and explicit owner approval. Map to
E05–E12, E13–E19, E20–E23, E31–E38 and H03/H06/H07; no new accepted gates.
