# Diplomat — local-first Zoho Mail adapter candidate

## Scope and evidence

The owner reported that a US Zoho Mail Free Self Client successfully issued access and refresh credentials, that account discovery returned HTTP 200 and one account, and that message listing and refresh succeeded. This is owner-reported prerequisite evidence, not a verified application integration. No actual addresses, credentials, account identifiers, message contents or account screenshots belong in this public repository.

Official references reviewed 2026-12-03:
- https://www.zoho.com/mail/help/api/get-all-users-accounts.html
- https://www.zoho.com/mail/help/api/get-emails-list.html
- https://www.zoho.com/developer/oauth/self-client/authorization-code-flow.html
- https://www.zoho.com/mail/help/api/post-send-an-email.html (future gated design only)

The current candidate implements only read_page(expected_email, access_token, approved=..., halt_check=..., limit=...). It is a library component, **not a native mailbox UI, token vault, polling service or sending feature**. No provider credentials are embedded. The caller must be a trusted local owner-side integration, not an agent or an untrusted document. Exact primary mailbox match; this conservative candidate does not support aliases, non-US data centers or every possible provider schema.

## Read boundary

- Exactly the fixed US host, HTTPS with standard certificate verification, two recognized GET routes, no redirects, no retries.
- Explicit True consent and current halt callback returning exactly False; check before setup, before requesting, after response and before exposing results. A transmitted request cannot be undone.
- Max 256 KiB per response, up to 32 account rows and 25 message-list rows, 12-second socket timeout (not a hard overall wall-clock budget). Validate numeric IDs, account availability, duplicate keys, duplicate account/message identities, JSON status and row types.
- Raw responses can contain personal data, so keep them transient and do not log, archive or send them to agents. Return only account/message/folder references, count and fixed false authority flags. Identifiers are omitted from repr, but remain sensitive and must not be serialized into reports.
- No fetching of bodies/attachments, remote images, HTML rendering, source-supplied URLs, receipt assertions, token renewal, posting, updating or deletion. No sender-authentication or complete mailbox claim.
- Standard-library-only; explicit source tripwire review for zoho_read's fixed HOST. This static tripwire is not an OS sandbox or complete security audit.

## Verification

Run from the source checkout:
    python -m unittest discover -s tests -p test_zoho_read.py -v
    python -m unittest discover -s tests -v
    python -m nexus_exchange.release_security source .

The local isolated final run executed 13 mocked HTTPS tests with no failures. Private red/green included the initially absent module and two additional path/halt boundary issues. The two tested files were parsed with Python 3.10 grammar. Full checkout failed DNS; the complete source scanner test and all integrated tests await hosted CI. Windows, actual provider schema, native UI and independent QA are not yet accepted.

## Release sequence

| Subgate | Acceptance target | Status |
| --- | --- | --- |
| D01 | Owner-confirmed account and list API compatibility | Owner-reported only |
| D02 | Owner-confirmed refresh-token issuance and renewal | Owner-reported only |
| D03 | Narrow, validated Zoho record in existing DPAPI vault; revocation, corruption, path and secret-log tests | Local schema implemented; Windows round-trip and runtime review pending |
| D04 | Bounded read adapter, trusted runtime wiring, native inbox, live owner test | Library candidate; integration pending |
| D05 | Exact send/attachment contract, verified identity, sandbox transport | Pending; disabled |
| D06 | Encrypted local message and attachment archive, retention/deletion | Pending |
| D07 | Council task-linked drafts and honest limitation notices | Pending |
| D08 | Aegis validation, Governor permission and halt integration | Pending |
| D09 | Explicitly authorized test-to-self with exact receipt evidence | Pending |
| D10 | Narrow standing consent, outbox recovery, safe correspondence | Pending; disabled |

Retain the E01–E42 denominator; no formal gate promoted by this increment. Local encryption is not end-to-end encryption or a certified government environment. No new credentials, domain, paid subscriptions or infrastructure are required now. No automatic sending, signatures, regulated brokerage, inventory, custody, payments or binding commitments. Use only authorized communication channels and independently validated recipient and contract scope.


## Protected record implementation (2026-12-03)

The existing AccountVault accepts a new local kind, zoho. Its version-1 record requires exactly version (integer 1), region (US), email, client_id, client_secret and refresh_token. Credentials are bounded nonempty ASCII token-shaped strings; email uses the same conservative syntax as the read adapter. The stored file name is fixed to account-zoho.dpapi. Shape validation before encryption and after decryption prevents additional provider URLs, scope claims, access tokens and sending flags from entering this record. Legacy account kinds remain unchanged. This is not a verified Zoho OAuth grant, a privilege boundary against arbitrary local code, or a guarantee of token compatibility. Credentials must remain owner-local; never log or serialize decrypted dictionaries to reports, agents or diagnostics. Forget removes only the local file; revoke at the provider when appropriate. No plaintext fallback, actual token renewal, live network call, new UI or automatic account import is implemented.

Local isolated verification: 16 passed / 17 run, one actual-Windows DPAPI test skipped, including 9 existing vault regressions. The preceding exact head passed Python 3.10/3.13 and Windows CI (1,811 Windows tests). The new actual-Windows synthetic round-trip and full integrated checks are pending.


## One-shot renewal candidate (2026-12-03)

Hosted Windows CI on the protected-record commit 2bb5ca8afe68144777a7df65511539426a96f860 explicitly passed the real DPAPI round-trip with synthetic credentials (1,819 tests run, one skipped, zero failures). This is runner evidence, not owner-machine verification.

New library function zoho_refresh.renew_access exchanges the selected Self Client refresh credential at the fixed US Accounts endpoint. The caller must explicitly authorize each operation and provide a current halt callback. Form parameters are sent only in the HTTPS POST body; no new scopes, caller-specified URL, redirects, retries, or persistence. The maximum response size is 16 KiB. Accept only a valid bounded Bearer credential, documented US API domains and positive lifetime up to one hour. Return a transient access token and reported lifetime; repr omits token, but do not serialize it or log it. Reject unexpected rotation rather than modify the vault. A later halt does not undo a transmitted request. Provider rate limits still apply; no background polling or automatic retry. No provider call was performed in development.

References:
- https://www.zoho.com/accounts/protocol/oauth/self-client/authorization-code-flow.html
- https://www.zoho.com/developer/oauth/web-server-apps/refresh-access-token.html (including request-body encoding)
- Context7 library /websites/zoho_accounts_protocol.

Verification: private red missing module, 9/9 green mocked HTTPS tests; Python 3.10 grammar; source and test blob identity matched. Integrated source tripwire test and hosted checks pending. Next D02–D04 integration is one owner-approved renewal plus one selected read page, with credential freshness, halt and redacted status handling. No UI or send feature yet.


## Bounded owner-side session controller

zoho_session.probe_mailbox(vault, expected_email=..., approved=..., halt_check=..., limit=...) composes the protected local record and existing one-shot renewal and list adapters. Fresh exact owner consent is required before vault access. It snapshots the validated selected record and rechecks record equality, halt status and a monotonic budget at each adapter checkpoint. A denied checkpoint latches denial; token lifetime is conservatively measured from session start and capped at 60 seconds at checkpoints. At most three provider requests; no retry, standing consent or scheduling. Returns only page count and fixed false completeness/authority flags, not mailbox identity, references, access token or credentials. No writes or sends. Caller must serialize account mutations and bind consent to the chosen mailbox. Checks cannot undo requests, establish atomic revocation, erase memory or impose a hard timeout.

Private 13/13 controller tests passed against mocked vault and adapter calls using stand-in dependency definitions; Python 3.10 grammar verified. Full exact-tree hosted regression pending. Native Accounts wiring, authenticated owner consent, integrated synthetic transport tests and actual provider smoke still pending D02–D04. No new formal E01–E42 gate accepted.


## Native Accounts controls candidate

The Accounts screen now includes Diplomat — Zoho Mail, Set up Zoho, Test Zoho read, and Forget. The setup asks for the US primary mailbox, Self Client ID, client secret and existing refresh token; credential entries are masked and saved only in the existing protected record. It does not contact the provider. Test is a separate explicit confirmation identifying the mailbox and scope (one renewal, account discovery and one page of at most ten references). The result displays count only, not an inbox total or verified sender. Credential record changes and halt checks deny the worker; both actions use the existing serialized desktop worker without implicit resume. Forget removes the local record only. These controls are not a mailbox content viewer, encrypted correspondence archive or dispatch feature. Do not paste credentials into chat, logs, issue trackers or repository files. No live provider operation was performed in development.

Private mocked-widget regression: 8/8 passed after expected red; no real desktop window or provider connection. Current hosted integrated regression, owner-authorized live read and independent review remain pending. D03/D04 remain partial, not formal acceptance.


## Integrated transport admission (2026-12-03)

The native Accounts candidate 339bcc326d05ac7e368d4bd21755fc153a336bbb passed hosted Python and Windows CI (1,850 Windows tests, one skipped, zero failures; all GUI and executable diagnostics successful). The new increment exercises the real vault, session, renewal and read modules together with synthetic cryptography, clock and HTTPS transport. All ten integration tests passed locally after seven expected failures against the exact predecessor. Explicit TLS setup followed by a fresh authorization checkpoint prevents sending credentials when halt, credential changes or budget expiry is detected during connection setup; implicit reconnect is disabled. This is not an actual TLS handshake test, atomic revocation or hard wall-clock deadline. No actual provider calls or sending. Current full hosted regression, independent review and owner-authorized real mailbox smoke remain pending. Run the targeted suite with python -m unittest discover -s tests -p test_zoho_transport_integration.py -v. No E01–E42 acceptance promotion.


## Bounded protected local draft retention (2026-12-03; D06 partial)

New offline library diplomat_archive.DraftArchive uses the existing per-Windows-user DPAPI implementation and guarded file reader. The fixed file diplomat-drafts.dpapi holds at most eight locally authored draft snapshots, each with up to 4096 UTF-8 bytes of text, exact draft/recipient SHA-256-shaped IDs and a UTC save timestamp. The existing 64 KiB plaintext and encrypted record bounds also apply; some combinations may hit the total bound before eight entries. This is not an inbox or an outbox. The caller must verify actual draft/recipient linkage, own the clock and directory, and serialize writers. No credentials, provider account IDs, message imports or attachments are collected by this library. Do not log or serialize the returned RetainedDraft object; repr hides IDs and body but does not protect memory.

Save, recall, forget and prune require exact owner consent and current halt callback. Existing record validation rejects malformed envelopes, invalid scope/body/time and duplicate pairs. Recall refuses expired snapshots (30 days), and future-dated archive records fail closed. Explicit forget or prune rewrites the protected current file, not guaranteed disk erasure, backups removal or automatic deletion. A full archive will reject additional drafts until explicit removal. Writes encrypt before touching a temporary file, flush it, compare previous ciphertext and recheck halt before replacement. This is best effort, not an atomic concurrent CAS, trusted timestamp, rollback detection, filesystem sandbox or guarantee against other same-user processes. A draft is not a sent message and carries no external authority.

Local test-first missing-module failure followed by 10 passed and one skipped of 11 focused tests on Python 3.13.5/Linux; exact account_vault dependency hash verified. Real temporary files, reversible test substitute for DPAPI, no plaintext fallback; actual DPAPI test awaits Windows CI. New source/test Python 3.10 grammar checked. No native integration or persistence of actual correspondence. Next: verify hosted encryption, independently validate scope and owner-side single-writer runtime and explicit retention/forget controls, then consider separate consent for imported messages. No automatic sending or attachments. Formal E01–E42 acceptance unchanged.


## Operator follow-up retention binding (2026-12-03; D06/D07 partial)

The preceding archive candidate passed actual Windows DPAPI draft round-trip and Windows executable verification (1,871 tests, one skipped, zero failures). The new diplomat_followup adapter and CorrespondenceWorkspace.retain_followup / recall_followup methods bind a protected local snapshot to the exact fresh preview derived from simulated reply history. They require explicit True confirmation, compare the complete historical-only preview including all authority flags, save the body and six provenance fields together, and revalidate the preview and runtime permit at each archive checkpoint with latched denial. A recall returns only exact matching bytes; missing/expired entries are absent and a newer reply or thread advance cannot present a stale snapshot as the current draft. Existing archive limits and separate explicit deletion remain in effect. No delivery, thread registration, message import, recipient verification, or commercial authority.

The new methods are not yet called by a native button. The trusted owner-side runtime still needs to supply the archive, clock, single-writer serialization and separate historical review/forget controls. A race remains between the final scope checkpoint and the file replacement, and there is no atomic transaction across the thread database and encrypted archive. Do not expose retained payloads to agents or logs.

Verification: 10/10 isolated mocked-callback tests on Python 3.13.5/Linux after missing-module red; Python 3.10 grammar checked. Added an integration test using actual controller and archive with synthetic encryption; full local checkout DNS failure prevented running it locally. Hosted integrated regression and independent review pending. No formal release gate promotion.


## Runtime-owned protected follow-up operations (2026-12-03)
The preceding binding candidate passed Python and Windows CI (1,882 Windows tests, one skipped, zero failures). RuntimeGuard.operator_action now accepts exact followup_retain, followup_recall and followup_forget fields with explicit True confirmation. The runtime owns the fixed encrypted archive path, clock, owner thread and active-operator serialization. The shared preview builder validates a fresh saved draft, recipient and thread; retain/recall recheck exact scope through the existing binding, and forget requires the exact existing historical recipient without requiring a current reply. It returns only RETAINED, MATCHED, ABSENT or FORGOTTEN status with historical-only and false authority flags, never archive text. A post-write failure may mean a write already occurred; no transaction across stores or guaranteed erasure. No UI controls yet; no sending or message import. Eight isolated helper tests passed; integrated dispatch/canonical refactor verification pending. Formal gates unchanged.


## Native protected draft controls (D06 candidate)

In Operator > Local correspondence on Windows, select a saved recipient. Preview local follow-up, then choose Retain to save the exact local draft in the existing protected archive, or Check retained to compare against the current exact preview. Forget removes the exact selected historical draft; it does not require a still-current preview. Every action requires its own confirmation, rechecks the selection and halt, uses RuntimeGuard (not direct storage) and returns only a status. On non-Windows these controls are disabled. Selection or preview changes clear the prior display/status. Retention is capped at eight entries, 4 KiB per draft and a 30-day recall limit; it is not automatic deletion, secure disk erasure, an inbox archive, or delivery. No authority or message transmission is added.

The preceding runtime candidate passed Python and Windows CI (1,891 Windows tests, one skipped). New isolated helper: 12/12 tests passed after private missing-module red; full checkout DNS unavailable. Source and frozen GUI smoke extended to exercise actual Windows protected retain/match/forget/absence with synthetic local context and verify no thread changes; new hosted results and independent QA pending. The owner should not treat this as an accepted release or verified live mailbox.
