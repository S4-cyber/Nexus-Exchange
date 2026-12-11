# Atlas: counterparty qualification

Atlas accepts a normalized Scout opportunity, a declared buyer profile, up to 100 declared supplier profiles, explicit required item classification codes and a delivery region. It returns deterministic, reason-coded candidates for human review. No network access, communications, transactions or external authority.

Profiles contain a registry scheme and organization identifier, name, roles (buyer/supplier), item classification scheme/code pairs, supported regions, currency, positive capacity as decimal text, source URL and observation timestamp. Identity is scoped to registry and identifier, never inferred from names. Capacity is a declared maximum in the opportunity currency, not verified credit, a supplier quote or an agreed price.

The caller must supply requirements and region explicitly; they are not inferred from title text. Matching requires exact classification coverage and region, same currency, sufficient declared capacity, distinct identities, valid roles and fresh observations. Council's opportunity freshness, deadline and value screening also applies. Missing or malformed required fields reject the batch. Aliases across registries, actual legal identity, beneficial ownership, consent, sanctions, licenses, credit, service availability and opportunity-to-buyer ownership require further verification. Eligibility is only a review suggestion, not an endorsement, order, bid or permission.

## Review ordering
The returned tuple now places eligible declarations first, ordered by descending declared observation time (UTC), with stable organization-key ties. All held candidates follow in stable organization-key order with their original reason codes. The ranking is a review convenience, not verification, a preference for a supplier, or authority to take action. Consumers should use candidate identity and eligibility, not row position, to select a party. No records are dropped; all existing screening criteria and the 100-supplier bound remain unchanged.

## Native local shortlist (review candidate)

Research → Atlas counterparties opens one native Tools pane, using the existing Back navigation. Select a local absolute-path JSON file containing the exact six top-level fields below. The file is read through the existing guarded local JSON byte reader (regular file, 256 KiB maximum, file identity checks and halt checks). There is no network access, automatic file discovery, export, persistence or link activation. No input path or document body is written to the archive by this pane. The snapshot in the pane is historical and must be reopened for fresh screening. A rejected selection clears the old shortlist; a cancelled file picker does not replace a previously labelled historical result. No authority is attached to a row.

The manifest contains an opportunity in Scout's normalized input schema, a declared buyer, up to 100 declared suppliers, explicit required classifications, and exact region. Amounts and capacities must be quoted decimal text. No duplicate JSON member names, numeric tokens, extra fields, or source-supplied authority flags are accepted. UTF-8 only, no actual customer data in public examples. The SHA-256 digest binds the exact selected manifest bytes, not the truth of those declarations. The selected row shows both parties' declared provenance, the opportunity's scope, snapshot timestamp and all hold reasons.

Synthetic example (dates shown are fixed example observations; stale or expired data will correctly be held):

```json
{
  "format": "nexus-atlas-review-v1",
  "opportunity": {
    "source": "example",
    "external_id": "sample-1",
    "title": "Synthetic procurement",
    "source_url": "https://example.org/notice",
    "retrieved_at": "2026-11-30T12:00:00Z",
    "deadline": "2026-12-01T12:00:00Z",
    "currency": "USD",
    "amount": "1000"
  },
  "buyer": {
    "scheme": "EXAMPLE",
    "identifier": "buyer",
    "name": "Synthetic buyer",
    "roles": ["buyer"],
    "classifications": [{"scheme": "CPV", "code": "30200000"}],
    "regions": ["US-CA"],
    "currency": "USD",
    "capacity": "2000",
    "source_url": "https://example.org/buyer",
    "observed_at": "2026-11-30T12:00:00Z"
  },
  "suppliers": [{
    "scheme": "EXAMPLE",
    "identifier": "supplier",
    "name": "Synthetic supplier",
    "roles": ["supplier"],
    "classifications": [{"scheme": "CPV", "code": "30200000"}],
    "regions": ["US-CA"],
    "currency": "USD",
    "capacity": "2000",
    "source_url": "https://example.org/supplier",
    "observed_at": "2026-11-30T12:00:00Z"
  }],
  "classifications": [{"scheme": "CPV", "code": "30200000"}],
  "region": "US-CA"
}
```

Independent source linkage, source access/retention authorization and identity verification are separate future gates. A file supplied by the owner is a declaration, not a verified source record or an approved recipient.

## Architecture references
- Open Contracting Data Standard v1.1.5: https://standard.open-contracting.org/latest/en/schema/reference/
- Organization identifiers: https://standard.open-contracting.org/latest/en/guidance/map/organization_identifiers/
- Role codelists: https://standard.open-contracting.org/latest/en/schema/codelists/

Adopts scheme-scoped identifier and classification concepts, not copied implementation code or a full OCDS profile. No extra dependencies. Use synthetic examples only in public tests.

## Next
Source-specific organization adapters; independently verified organization linkage and classification requirements; bounded profile persistence; exact archive-to-manifest linkage and explicit human review; quote-based risk-adjusted economics. Never use tender budget as guaranteed revenue.

## Scout-bound party-only review (review candidate)

Research → Browse leads → select a saved lead → Review Atlas opens the existing
Tools pane with the exact source, lead key and observation SHA-256 pinned from
the selected historical row. Choose a party-only JSON file with format
`nexus-atlas-scout-declarations-v1` and exactly the fields `format`, `buyer`,
`suppliers`, `classifications`, and `region` (same declaration syntax as the
standalone manifest, but omit `opportunity`). A bound pane refuses standalone
manifests, source overrides and authority fields. The standalone pane refuses
party-only files. No need to retype the opportunity or its provenance.

The trusted workspace resolves the current saved observation by source/key and
requires the exact selected digest, both before and after qualification. Missing,
superseded, malformed or changed scope fails closed; halt/busy checks remain in
force. The archive is not an independently verified source and has no verified
opportunity value; all bound candidates are held, with original Scout blockers
retained. Buyer ownership, actual classifications, capacity, currency, consent
and licensing remain unverified. Neither manifest mode grants outreach, quotation
dispatch, payments or other commercial authority. No file contents, identities,
or review results are persisted by Atlas. Source lifecycle and evidence must be
independently revalidated before any future commercial handoff.


## Compiled procurement organization claims (backend review candidate)

`ocds_parties.inspect_organizations(raw, now=..., halted=False)` accepts exact bytes of an explicitly authorized local compiled-snapshot manifest, using the same bounded parser and latest-release selection as the existing offline importer. It emits an in-memory projection for each selected active tender: exact manifest SHA-256, release and opportunity keys, source URL, retrieval/publication times, and role-linked scheme-scoped organization digests compatible with Atlas. A buyer claim requires an exact buyer reference to a party explicitly declaring the buyer role. Supplier claims are source-asserted roles only, not proof of capacity, participation, availability, identity or consent. Ambiguous relevant registry identities, malformed roles and repeated party references reject the batch. Missing roles/identifiers and opportunity screening reasons remain holds. Names, contact details, addresses and raw registry identifiers are not projected. Digests are pseudonymous identifiers, not anonymization. Source URLs remain local and must be handled under source/retention permissions. No network, persistence, UI integration, automatic matching or outreach; no verification or authority. The digest binds the supplied bytes only, not an archived observation or authentic publisher. A later trusted file boundary and independent exact evidence review are required before using this projection in Atlas.


## Native compiled organization inspection (review candidate)

The standalone Research → Atlas counterparties pane now offers **Inspect compiled organizations (256 KiB)**. It uses the same guarded, explicit local JSON reader as the Atlas declaration workflow, with a 256 KiB native input limit (the pure projection supports 2 MiB). Results replace the previous declaration shortlist and display only source-linked role claims, scheme-scoped digests, provenance and hold reasons in the existing details area. Rejected or halted operations clear the prior result; cancellation preserves the labelled historical result. No file path, raw name or contact fields are retained or displayed by this mode. No network, export, persistence or qualification occurs. The control is intentionally unavailable in a Scout-bound pane: the compiled format's release-derived key is not an online Scout notice key, and matching those identities without evidence is unsafe. Independent identity review, exact saved observation linkage and capacity/requirements evidence remain outstanding.


## Archive-matched compiled observation review (backend candidate)

`inspect_archived_organizations(raw, opportunity_key=..., archive=..., now=..., halted=False)`
requires one explicit release-derived opportunity key and an existing trusted
local `OpportunityArchive`. It compares the complete canonical normalized
observation (including title, source, retrieval/publication, deadline and value)
to the newest saved retrieval for **that exact release key**, returning the
SHA-256 of the canonical stored observation payload. Missing, changed or
superseded retrievals fail closed; no archive writes occur. The separate
manifest SHA-256 still binds only the supplied file bytes. Party fields were
not stored by the observation archive, so changed party declarations can match
the same normalized observation: `PARTY_CLAIMS_NOT_ARCHIVED` is mandatory,
alongside all existing source holds. This is not proof of original document
bytes, current contracting-process status, cross-release completeness,
authenticity, identity, capacity, consent or authority. No online Scout ID
equivalence is inferred. Native selection/independent verification remain
separate follow-up work.


## Native compiled archive comparison (review candidate)

The standalone Atlas pane now offers **Match compiled archive** beside the
unbound inspection. Select a bounded local compiled JSON manifest: every
projected release must match its newest saved normalized observation in the
application-owned compiled opportunity archive (not the online Scout lead
store). This is an all-or-nothing batch, evaluated against one read transaction;
missing, changed or superseded records reject the entire selection and clear
previous results. No archive is created or migrated by this mode: the existing
absolute-path file is opened using SQLite read-only URI mode, query-only and
trusted-schema off. Final file symlinks are rejected; the archive directory
remains a trusted local application boundary. No archive path or private party
fields are displayed. The result shows the separate manifest and normalized
observation hashes and the mandatory PARTY_CLAIMS_NOT_ARCHIVED hold. This is
historical matching only, not authentication of original bytes, current process
status, buyer/supplier identity, capacity, consent or authority. No network,
qualification, export or commercial action. The online Scout-bound pane remains
separate and cannot use this mode.


## Archive-linked role correlation (backend candidate)

`ocds_parties.correlate_archived_declarations` compares a selected compiled
manifest's exact source-asserted role/key pairs with separately supplied Atlas
buyer and supplier declarations. It requires the exact latest normalized
archive observation for that release and rechecks it before returning.
Existing Atlas classification, region, capacity, freshness, role and currency
screening reasons are preserved alongside the source holds. Supplier rows are
bounded by the existing Atlas limit, sorted by stable identity and retain
only pseudonymous keys, role-overlap flags and reason codes. The output
includes the minimal source projection and both archive and manifest digests;
no declaration names, contact details or raw identifiers are retained.

Role overlap is a research convenience, not independent identity
corroboration. Missing overlap means only that the selected manifest did not
assert the exact role; it does not prove a supplier is unsuitable. Even
exact matches remain held with PARTY_CLAIMS_NOT_ARCHIVED and
INDEPENDENT_PARTY_VERIFICATION_REQUIRED. No persistence, automatic source
discovery, identity authentication, recipient selection or authority. Use a
trusted read-only archive transaction at the future native file boundary.


## Native compiled role correlation (review candidate)

The standalone Atlas pane offers **Correlate archived declarations** when the
application-owned compiled archive is configured. Explicitly select a compiled
manifest, then a separate party-only declaration JSON (each at most 256 KiB).
Use format `nexus-atlas-compiled-declarations-v1` with exactly these fields:
`format`, `opportunity_key`, `compiled_manifest_sha256`,
`archive_observation_sha256`, `buyer`, `suppliers`,
`classifications`, `region`. Copy the three exact scope values from Match
compiled archive; party and requirement syntax matches the earlier Atlas
manifest example. No duplicate keys, numeric tokens, authority flags, or
opportunity overrides. An exact file digest prevents substitution of party-only
source changes; the separate observation digest pins the saved normalized
record. Both selected files are read through the guarded local boundary and
the existing archive is opened read-only. The result includes the separate
declaration digest, role overlap and pseudonymous identities; every supplier
remains held, including exact matches. No network, persistence, export or
commercial authority. Rejected or halted work clears the prior display;
cancelling either picker preserves a previously labelled historical display.
Independent organizational evidence collection and authenticated review remain
outstanding.


## Opt-in local organization claim memory (review candidate)

The backend `organization_memory.py` adds an explicit, default-denied retention contract for minimal compiled organization claims. It is not automatically invoked by the Atlas pane or Scout. A trusted caller must supply explicit consent, a known non-halted state, an existing writable OpportunityArchive and a selected manifest. The source cannot grant consent. Retention reprojects the original bytes and requires the exact latest normalized release observation within one SQLite write transaction. Only the opportunity key, manifest and observation SHA-256 digests, capture timestamp, scheme-scoped organization fingerprints and source-asserted buyer/supplier roles are retained. Raw documents, names, registry IDs, contacts, source URLs, capacity and eligibility are not stored in this table; the source reference remains available through the existing observation archive.

`retain_compiled_claims` is idempotent for a matching receipt and does not extend its original capture timestamp. `recall_compiled_claims` requires the exact opportunity and manifest keys, explicit consent and a current archive match in a consistent read snapshot; expired, future-captured, missing or superseded receipts cannot be recalled. The cap is 1,000 receipts, 100 claims each and a 16,000-byte canonical claim payload. SHA-256 checks bind stored scope and content against accidental corruption, not against a malicious database writer. The 30-day recall window is measured from explicit local capture; `purge_expired_claims` performs explicit logical deletion after expiry, not automatic physical erasure, backup deletion or a legal retention determination. Reimport after explicit purge requires new trusted consent. No persistence of review dispositions, independent identity verification or authority. These pseudonymous claims can still constitute sensitive data; keep the archive local, and independently review lawful source retention, immediate revocation and UI consent before wiring the feature. All historical claims remain unverified, with no external permissions. Separate independently collected evidence is still required.

## Exact claim revocation (backend review candidate)

`revoke_compiled_claims` requires the exact opportunity key and manifest digest, trusted explicit consent and known non-halted state under the existing local research Governor. It deletes one receipt in an independent SQLite write transaction without decoding the claims, requiring fresh source evidence, creating a missing table or deleting opportunity observations. Missing receipts return zero; successful deletion returns one. A caller-owned transaction is never rolled back if acquisition of the write transaction fails. Other receipts and connection-local TEMP tables are unaffected. Subsequent fresh recall transactions cannot retrieve the deleted receipt; an already-open read snapshot may still see its prior state. Revocation is logical deletion, not secure media erasure, backup cleanup, a retention/legal decision or a tombstone. A later reimport requires fresh explicit consent. No automatic retention, UI or authority. Native consent/revocation and a separately reviewed privacy-only deletion path during emergency halt remain outstanding.

## Native stored receipt inventory (review candidate)

The standalone Atlas **List stored organization receipts** control reads the
existing application-owned compiled archive in read-only mode after an explicit
local user action. It lists only exact opportunity/manifest digest pairs in
stable order, including expired, superseded and corrupt-payload records so
future deletion controls need not reconstruct the source. A missing table
returns an empty inventory; a missing archive, malformed key, duplicate pair
or more than 1,000 rows rejects the inventory. No schema creation, payload
decoding, source reading, identity authentication, eligibility or authority.
The result is historical metadata, not a successful claim recall; halt or
busy state clears previous output and rejects the action. No new write
controls, privacy-only halt exception or automatic retention are introduced.


## Native exact organization receipt recall (review candidate)

After **List stored organization receipts**, choose an indexed receipt in the
read-only selector and select **Recall stored claims**. The exact full digest
pair is taken from the bounded inventory, not editable text. Selection alone
does not recall any payload. The explicit action opens a fresh read-only
snapshot and applies the existing 30-day, current observation and payload
integrity checks. Missing, expired, superseded and revoked receipts do not
return claims. Rejected operations clear prior claim text; other Atlas views
clear the selector. Recalled minimal role/scheme/fingerprint rows are labelled
historical and unverified, with no identity, eligibility or authority grant.
No source file read, automatic retention, write or transmission. Native
retention and revocation still require a separately reviewed writable boundary.

## Native exact receipt removal (review candidate)

After listing stored receipts, select one digest pair and choose **Remove selected
receipt**. The default-No confirmation displays both complete digests; declining
does not write. The application rechecks current selection and halt/busy state
after the dialog, then opens only the existing application-owned archive and
rechecks local Governor consent before mutation and commit. The exact deletion
does not need the original manifest or a decodable claim payload. It preserves
other receipts and opportunity observations; a missing receipt is a no-op. The
selector and old claim text are cleared before a confirmed write; list again for
a fresh inventory. A precommit denial rolls back the local deletion. No source
request, external action, automatic retention or privacy-only exception during
halt. This is logical deletion, not secure erasure, backup removal, a retention
law determination or a guarantee against an already-open read snapshot. Later
reimport requires separate explicit consent; native retention remains outstanding.

## Pinned retention transaction (review candidate)

The existing trusted `retain_compiled_claims` backend now accepts optional
paired `expected_manifest_sha256` and `expected_observation_sha256` pins
from a prior explicit review and a trusted `halt_check` callback. Supplying
one pin requires the other. The transaction compares fresh source projection
and latest saved normalized observation to the pins before schema or row
mutation. A dynamic denial after write-lock acquisition, before mutation
or before commit rolls back its own transaction. Receipt insertion verifies
the exact binary key pair, single-row change and canonical readback, rejects
main/TEMP triggers and duplicate scoped rows, and retains the original
capture time on replay. Legacy trusted callers remain compatible. This
does not authenticate the source or confer commercial authority; no new
native save action, automatic retention or secure erasure. Next, expose a
bounded selected-file preview/confirmation path using the existing-only
archive writer and the runtime's current halt/busy state.

## Selected-file retention boundary (review candidate)

`atlas_memory_retain.preview_selected_receipts` reads one explicitly
selected local compiled JSON through the existing bounded guarded reader.
It matches every selected observation in one read-only archive snapshot
and returns immutable minimal receipt previews (key, manifest/observation
digests, hashed identities and role/scheme only). It never writes.

`retain_selected_receipt` accepts one preview from the trusted caller's
confirmation surface, explicit True consent, and a live halt/busy callback.
It re-reads the selected file, rejects changed bytes, opens only an existing
trusted archive without running its schema-creating constructor, then
rechecks the latest observation and runtime state in the retention
transaction. Replay preserves original capture time; no raw source or path
is persisted. The preview is not a bearer authorization token or source
authentication. UI wiring, confirmation lifecycle and independent review
remain outstanding.

## Native retention preview and confirmation (review candidate)

In the standalone Atlas Tools pane choose **Preview retention**, select a
local compiled JSON, then select one matched opportunity in the inline
selector. The detail area shows complete opportunity, manifest and saved
observation digests and minimal historical role claims. Choose **Retain
selected receipt** only after reviewing them; the default-No confirmation
shows the exact scope and the 30-day recall limit. Expiry is not automatic
deletion. The selected source is freshly read and pinned to the same
archive observation by the existing transaction. No source path or raw
document is persisted. No independent identity or commercial authority is
inferred. Cancellation, a different selection during confirmation, runtime
denial, hidden pane or another review invalidates the transient preview.
The selector clears after a write; list stored receipts to recall or remove
them. The Scout-scoped declaration pane has no retention controls. The
native integration awaits hosted GUI/frozen and independent release review.

## Offline SEC-format claim comparison (backend candidate)

`atlas_sec_evidence.review_sec_claim` accepts one explicitly selected claim
from a trusted caller's bounded historical review, the exact opportunity,
manifest and observation digests, the original declared CIK spelling, and
local SEC-format response bytes. It accepts only the explicitly application-
local `NEXUS-SEC-CIK` scheme; this is not an official org-id registration
code or an automatic mapping from US-SAM, EIN, other registries or names.
The existing Atlas hash uses the original identifier spelling; only the
expected SEC submissions endpoint uses 10-digit zero padding. The existing
SEC parser validates the response CIK and operating-company metadata.
See the [SEC public submissions API documentation](https://www.sec.gov/search-filings/edgar-application-programming-interfaces).

The immutable result contains scope and response digests, role, expected
endpoint, evaluation time and all SEC parser holds plus unauthenticated
local origin and pending archive revalidation. It omits names, contact
details, raw response bytes and arbitrary source URLs. A matching CIK
does not establish independent collection, actual legal identity,
authority, demand, capacity, contact consent or commercial eligibility.
The expected endpoint is not a claim of retrieval. Source authenticity,
fresh archive scope and selected-file permissions must be validated at
the trusted application boundary; no new native controls, persistence,
network access or automated crosswalk yet. No source-specific hold is
removed and all authority flags remain false.

## Selected local SEC file and exact stored receipt (backend candidate)

`atlas_sec_selected.review_selected_sec_evidence` takes a previously recalled
`ClaimReceipt`, one selected organization digest, the original declared CIK
spelling, a selected local JSON file and explicit trusted consent. Invalid
scope, unknown/halted runtime or expired receipt fail closed. The current
receipt is recalled from the existing read-only archive before the guarded
file read, with the existing native 256 KiB JSON limit. The exact immutable
receipt must match, including capture time and claims. After comparison a
separate fresh read-only recall must still match; a revoked, superseded,
expired or changed receipt, clock regression or late halt rejects the result.

The result retains all conservative SEC-format comparison holds. This is a
point-in-time historical comparison, not atomic protection against later
archive changes or proof that the file came from SEC. It never creates an
archive, persists raw bytes/path, issues network requests, or grants
eligibility, identity verification or commercial authority. A native trusted
selection and consent surface is the next candidate; independent evidence
acquisition and authentication remain separate.

## Native local SEC evidence review (review candidate)

In standalone Atlas with an existing compiled archive, list stored organization
receipts, select one exact digest pair, and choose **Recall stored claims**.
Only recalled claims explicitly declaring the application-local NEXUS-SEC-CIK
scheme populate the separate inline selector. Choose one to see the full
organization and observation digests, enter the original CIK spelling, and
choose **Review local SEC JSON**. Select a local submissions-format JSON file
(up to 256 KiB) and confirm the exact scope in a default-No dialog. No network
request is made. The existing backend revalidates the receipt and local file,
including fresh archive snapshots before and after comparison. The original
CIK spelling is required; zero padding is only for the expected endpoint.

The report is historical, includes every hold and the exact local response
digest, and labels the fixed SEC endpoint as expected, not retrieved. Names,
contact fields, local paths and raw bytes are not rendered or persisted.
A matching CIK does not authenticate the response origin, independently
establish legal identity or grant eligibility, consent or authority. The
selected claim and CIK entry are one-use transient controls; cancellation,
failure, another receipt/review, hidden pane or scope/runtime change invalidates
the corporate selection and report. The Scout-bound declarations pane does
not expose these controls. Independent identity verification and release
review remain pending.

## Explicit archive-bound SEC provider read (backend candidate)

`atlas_sec_provider.review_fetched_sec_evidence` prepares one read-only
public-company metadata request using the existing fixed SEC adapter. It
accepts only the exact previously recalled `NEXUS-SEC-CIK` claim, original
CIK spelling and a trusted owner's explicit consent to send that CIK and
their actual requester business/contact in the SEC-required User-Agent
header. Exact fresh receipt snapshots bracket the operation; ambiguous
claims, expiry before transmission, clock regression, archive change or
halt deny or withhold results. The existing adapter enforces its single
request, rate and response limits without automatic retries.

The returned immutable projection is adapter-reported public metadata:
exact archived scope, organization key/role, fixed endpoint, response
digest, retrieval time and all conservative holds. It does not return
requester details, company name, raw response or arbitrary source URLs.
Inconsistent adapter report fields and authority flags are rejected.
Origin authentication and independent identity verification are not
established; commercial eligibility, contact permission and authority
remain false. A late halt cannot undo a request already transmitted.
No persistence, background provider dispatch or native control is
introduced. Tests patch the transport and archive recall; no real SEC
request or new commercial action was performed. A separately reviewed,
default-denied native consent surface and actual archive integration
fixture remain required.

## Final receipt publication freshness

Both selected-file and explicit SEC provider review sample the aware UTC
clock again after final archive recall. Expiry at the 30-day boundary
during that recall, or clock regression, withholds the report. This
does not change its original evidence timestamp or issue a second
provider request, and does not authenticate the source. Two focused
regression methods exercise both paths. Three additional synthetic
integration methods exercise actual archive retention and read-only
recall, revocation during a substituted provider request, supersession
and expiry before lookup. Full archive integration awaits hosted
verification; no live provider call or new native controls.

## Exact SEC consent preview (backend candidate)

The transient `prepare_sec_provider_consent` function validates the same exact
receipt/organization scope used by both evidence review paths and the existing
SEC adapter's requester header rules. It supplies the original CIK, fixed GET
endpoint, claimed role, receipt digests and exact User-Agent for a future
owner-only confirmation dialog. Previewing requires no archive access or
network; it grants no approval, does not establish receipt freshness, and
must never be serialized or logged (the dialog contains requester details).
The existing provider backend uses the same preparation before calling its
adapter; Governor and fresh receipt checks remain mandatory. Native dispatch
is not wired: a responsive owner-thread consent/worker lifecycle and
scope-safe result delivery must be verified before exposing the control.

## Explicit provider worker boundary (review candidate)

`SecProviderTask` submits exactly one explicitly approved prepared SEC read to an existing executor. The desktop owner thread alone polls or cancels; the worker sees only a thread-safe halt predicate and cancellation event, never widget callbacks. Owner polling checks exact result scope before returning a single terminal outcome. The desktop must reserve its shared busy slot until terminal drain, cancel on selection changes, hiding, closing and halt, and never treat a preview as permission. Provider freshness checks remain mandatory. This is cooperative cancellation, not an OS sandbox or reversal of a transmitted request. Requester fields must remain transient; no new automatic acquisition or outreach. The native dispatcher and confirmation form are not wired in this increment.

## Desktop shared dispatch reservation (review candidate)

The root-owned SEC dispatcher uses the existing desktop executor, busy interlock and periodic owner-thread tick. A reservation survives cancellation until the worker returns a terminal outcome. Emergency halt cancels it immediately; resume remains blocked until drain, and close suppresses delivery before executor shutdown. Per-task cancellation handles cannot cancel a later job. Callback failures release the reservation without reporting requester data. The native GUI smoke exercises halt, blocked resume, terminal discard, and a second synthetic completion via the real root tick (no network). The live owner consent controls are not yet connected to this dispatcher; no additional public read path is exposed. Next: native consent and generation-bound workspace callback, hide/destroy invalidation, and requester field cleanup.


## Native archive-linked SEC metadata consent (review candidate)
The standalone Atlas pane offers **Fetch SEC metadata** after recalling one stored claim and selecting its exact original CIK. Two transient requester prompts and a default-No confirmation disclose the CIK, endpoint, receipt fingerprints and actual requester header. A confirmation is not a commercial authorization. The shared desktop dispatcher reserves one worker; navigation, receipt changes, close and emergency halt invalidate the selection and discard pending results. An already sent request cannot be undone. The inline historical report contains only source, scope and response fingerprints, retrieval time and hold reasons; no raw response, requester fields, persistence or identity/eligibility clearance. No automatic retries. The Windows GUI smoke test uses an owned synthetic worker to exercise refusal, hidden-pane cancellation and successful completion. No real SEC requests in development.

## Same-scheme CIK alias exclusion in qualification (review candidate)

Atlas qualification compares explicit NEXUS-SEC-CIK claims using positive
1–10 ASCII digits and ten-digit zero padding, matching the existing SEC
adapter syntax. Original spelling, Counterparty key and archive evidence
fingerprints are unchanged. A buyer and supplier declaring the same padded
CIK remain held as SAME_ORGANIZATION; a supplier batch containing two
spellings of the same CIK is rejected rather than counted twice. Invalid
CIK claims cannot pass qualification. Other schemes remain exact and
scheme-scoped; no cross-registry inference or verification is performed.
This is a conservative exclusion on declared identifiers only, not a
positive identity, capacity, demand, contact or authority determination.


## Historical corporate metadata correlation (backend candidate)

`atlas_sec_correlation.correlate_sec_metadata` joins one previously obtained
SEC provider metadata report to one selected supplier row in the existing
compiled-archive declaration correlation. The report may concern that exact
supplier or the exact buyer. The trusted in-process caller must supply the
historical qualification, original CIK spelling, selected receipt, explicit
consent and current halt predicate. The opportunity, manifest and observation
digests, complete role claims, chosen identity, provider endpoint, retrieval
time and response digest must agree; missing or changed/expired receipts and
duplicate candidates fail closed. Fresh read-only receipt recalls bracket
the join. All original candidate and provider holds are retained; eligibility,
identity verification, contact permission and authority stay false.

This is an in-memory historical research annotation, not an authenticated
provider record, fresh re-score, independently verified identity or binding
to declaration-file bytes. No request, storage, new UI, automatic retry or
commercial action occurs. Native selection and generation-bound display,
fresh qualification at the next workflow boundary, and independent
identity/economic evidence remain future work. Synthetic tests include
mismatched scope, alias spellings, missing holds, denial and recall revocation.

### Two-party role consistency

Before attaching corporate metadata, the selected buyer and supplier role
flags must both match the exact recalled claims, including the party not
covered by the provider report. Non-boolean role flags and missing
non-asserted-role holds reject the join. Legitimately unasserted roles stay
held and visible; this does not establish legal identity, fresh capacity or
contact permission.

## Native historical corporate candidate attachment (review candidate)

After a successful explicit SEC metadata read, standalone Atlas exposes
**Load corporate candidate files**. Select a compiled manifest and its
matching declaration file. The inline selector lists only the supplier
covered by a supplier report, or candidates of the exact buyer covered by
a buyer report. **Attach selected metadata** asks for default-No local-only
confirmation. Both local files are freshly reviewed; the declaration digest
and entire historical qualification must still match the preview. The
existing correlation boundary recalls the exact receipt before and after
the join. Changed files, stale receipt, changed selection, backward clock,
halt or navigation withhold the result. No new network call, persistence or
commercial authority occurs. Paths, preview and report context are transient
and consumed after attachment or cancellation. The display preserves all
candidate and provider holds. It is not a Council score or independently
verified commercial identity. Council integration and independent acceptance
remain pending.


### Candidate attachment boundary (review candidate)

A confirmed two-file review returns an immutable CandidateAttachment containing the exact declaration digest, compiled release key and correlated historical SEC metadata, including all original holds. The attachment verifies the returned buyer/supplier pins, metadata, and exact hold union before native display. It identifies the compiled-opportunity-archive namespace explicitly. A compiled archive observation digest must not be treated as a Scout lead-store observation digest or a saved Council scenario context. No current assessment, persistent grant, authority, contact permission or new provider call follows. Council integration requires an independently validated cross-store scope mapping and fresh review.


### Independent attachment-shape checks (review candidate)

Before carrying an already correlated historical result forward, the attachment
boundary rejects malformed digest fields, noncanonical SEC endpoint shape,
metadata predating the compiled retrieval, wrong or unasserted metadata role,
duplicate/malformed supplier keys, non-boolean role flags, unexpected eligibility
and invalid or duplicate hold codes. This is defensive validation of trusted
in-process results, not authentication, current receipt recall, a permission
grant, or a cross-store mapping. A future Council consumer must revalidate both
stores independently. The compiled archive hashes publisher/release identity;
Scout hashes its own provider/notice identity and uses a different observation
schema. Do not map by equal-looking digests, titles or organization names.


## Contracts Finder historical cross-store link (backend candidate)

The owner-only `link_cf_compiled_scope` helper matches a selected `uk_contracts` Scout record to a separately archived compiled manifest with publisher `contractsfinder.service.gov.uk`. It pins both distinct keys and observation digests plus the raw manifest digest and re-reads the stores. Matching release identity, OCID, canonical source link, title, publication and deadline is required; a newer or conflicting observation rejects the link. It preserves all Scout holds and adds explicit no-authentication/no-scoring holds. This is local historical context, not proof that the compiled data came from the provider or is current, and cannot verify counterparties or grant authority. No UI, Council wiring, persistence, network or automated retries. Other sources remain unsupported.


### Council corporate history context (backend candidate)

`build_council_corporate_context` accepts only a cooperating owner runtime's fresh local review callbacks, not an agent-supplied packet. It matches the exact saved Council plan and Scout observation to the separate compiled release and corporate attachment. It checks both snapshots, repeats both evidence reads, checks elapsed review time and returns a bounded, separate historical projection beside the unchanged Council evidence packet. No scoring input, verified identity, contact authority or current decision follows. Runtime/UI wiring, real archive integration and independent review remain outstanding; this is not a distributed transaction or authorization token.


### Owner-scoped Council corporate context runtime
The trusted desktop runtime can now call `RuntimeGuard.council_corporate_context` with an exact transient CandidatePreview, selected supplier key, explicitly selected local compiled/declaration files, saved plan ID and confirmed=True. It requires the idle owner thread, an unhalted healthy runtime and existing fixed local stores. It repeats the existing selected-file correlation and receipt review, and opens fresh read-only Scout and compiled archive handles for each linkage review. It does not perform SEC requests, persist the result, register a Council attempt or grant commercial authority. The established Council inspection can initialize its own existing store schema; no claim of zero physical database writes across every inspection is made. Native UI selection/consent generation and integrated fixture coverage remain outstanding.

Council corporate context performs a final saved-plan inspection after both local evidence recalls. The final validated snapshot supplies the evidence packet; scope or clock drift rejects the result. This remains a bounded local check, not a cross-database atomic snapshot or independent authentication.

### Read-only Council inspection
The corporate context runtime uses `ScenarioCouncil.inspect_read_only` for every fresh saved-plan inspection. Existing owner profile and Scout scenario evidence stores are opened without schema initialization via SQLite URI read-only mode and query-only mode. Missing stores or missing schemas withhold the context rather than repairing or creating evidence. This does not make separate stores atomic, authenticate source facts, or create commercial authority.

The trusted runtime now rejects noncanonical candidate selections before opening evidence stores, in addition to the existing independent selected-file revalidation. The new integration fixture exercises actual saved Contracts Finder scope and retained receipts with synthetic transport only; acceptance awaits CI. No live acquisition or authority is introduced.

### Native saved Council plan review (candidate)
Standalone Atlas now offers an inline exact saved Council plan ID and local-only review button after candidate file selection. Paste the saved 64-character ID from the scenario workspace; no automatic search or authority. The default-No confirmation pins plan, supplier, declaration and response. Selection/generation changes cancel before runtime dispatch or display. The existing owner runtime rechecks idle/halt and both stores; result is transient in the existing details pane, with no export or scoring change. Native regression and independent QA await hosted execution.

### Scoped saved-plan discovery backend (candidate)
The owner runtime can enumerate at most 100 saved plan IDs from the exact current Contracts Finder observation and declared profile revision, using existing read-only stores and the selected manifest digest. Two bounded recalls must agree. A discovered ID is not an eligibility decision, consent token or permission; the existing exact review must still rerun. Native selection is not wired in this increment. No network calls or new storage.


### Native scoped Council plan selector (candidate)
Atlas now places the saved-plan controls on a separate inline row. Find saved Council plans requests default-No consent, recalls only the bounded exact local scope and displays a read-only list with no automatic selection. Refresh clears the previous list; empty, malformed, cancelled or changed scope results cannot enable review. Explicitly select a returned plan and confirm the existing independent revalidation. No network, writes, scoring or authority; no manual ID bypass. Native verification pending.


### Descriptive saved-plan choices (candidate)
The exact local scoped discovery now exposes fixed, bounded historical assumption summaries. The inline selector displays creation date, assumed USD compensation (or unknown), and assumed delivery days (or unknown). Numbered choices distinguish otherwise identical labels; their exact full IDs remain separate and appear in the independent final confirmation. No automatic choice, free-text ID bypass, score or authorization. Refresh clears the prior list; a changed supplier requires renewed discovery. This projection does not authenticate evidence or establish atomic cross-database consistency. Native verification pending.


### Historical scenario comparison (candidate)
Successful scoped discovery renders numbered choices and their saved assumed cost total, missing financial inputs and recorded reference counts in the existing details panel. Seven cost categories must all be known before displaying the exact total. Recorded references are metadata associations, not authenticated evidence, and the reference table is never created during discovery. If absent, coverage is unavailable. Each recall uses one read transaction for the current scoped scenarios and reference metadata; there is no cross-database atomicity claim. Counts cannot establish evidence identity or truth, and the final selected-plan review independently revalidates. No ranking, automatic selection, financial recommendation, new evidence reads or external authority. Refresh/cancellation and supplier change clear the comparison. Hosted and independent verification pending.

### Draft-only corporate inquiry preview
The owner runtime can now request a local, recipient-free inquiry preview from the exact saved Council plan and selected corporate candidate. It repeats the existing read-only context review and checks local DRAFT permission and consent. The preview binds the selected plan, supplier, profile and context fingerprint. Four fixed question topics are ordered by unresolved assumptions, but all remain present even with recorded references. The text contains no assumed prices, raw evidence, internal identifiers or contacts. It does not create a saved Operator quotation request, authorize a recipient, open a thread, or contact anyone. Digest consistency is not independent authentication. Native presentation and hosted integration verification remain pending.

### Native draft inquiry preview (candidate)
An optional inline Atlas action uses the same explicit discovered plan and supplier selection as Council review. Default-No confirmation, generation checks before and after dispatch and the trusted RuntimeGuard DRAFT permission are retained. The display accepts only the exact held preview schema, matching plan and supplier identities, canonical fixed question text, unique ordered review topics and matching preview digest. It renders the body in the existing details panel and consumes the transient selection; no recipient selection, saved draft, sending, external authority or new network call. Digest checks are not source authentication. Independent QA and hosted native regression pending.
