# Nexus Exchange — owner-side chronological roadmap

**Purpose:** The owner supplies approvals, local test evidence and business decisions. Engineering handles the code, tests, review, source integrations, packaging and documented acceptance. This is a checklist, not permission to transact. Do not publish private information. Formal acceptance remains E01–E42, with 0/42 accepted as of this candidate.

## Phase 1 — establish repeatable development (do first)

- [ ] Open PowerShell on an owner-controlled Windows development account with no live commercial data or credential vaults. Check Git and Python 3.12 x64; GitHub CLI and Codex are useful optional tools. Do not install tools already available. Obtain missing software only from https://git-scm.com/downloads/win , https://cli.github.com/ , https://www.python.org/downloads/windows/ and https://developers.openai.com/codex/cli/ . Use normal user-level installation and sandbox approvals; never grant blanket administrator, disk or network permissions.
- [ ] Create a fresh test checkout separate from all existing runtime installations and Operative. The repository is public; cloning needs no API key. Run from a NEW directory (if Nexus-Exchange-QA exists, select another unused name):

~~~powershell
Set-Location $HOME
git clone --config core.autocrlf=false --branch review/ollama-captured-council-review --single-branch https://github.com/S4-cyber/Nexus-Exchange.git Nexus-Exchange-QA
Set-Location "$HOME\Nexus-Exchange-QA"
git status --short
git rev-parse HEAD
~~~

- [ ] Check [PR #120](https://github.com/S4-cyber/Nexus-Exchange/pull/120) and its exact head checks. Wait for the approved review candidate to be identified in the sprint report; do not execute arbitrary pending or unreviewed code. Select the published full SHA and keep a clean detached checkout. Do not run git reset --hard or delete files to make tests pass.

~~~powershell
git fetch origin review/ollama-captured-council-review
$ExpectedCommit = Read-Host "Reviewed full 40-character commit SHA"
git switch --detach $ExpectedCommit
git status --short
py -3.12 -B tools/owner_verify.py --expected-commit $ExpectedCommit
~~~

- [ ] Copy only the final line beginning NEXUS_OWNER_VERIFY into the project conversation (after inspecting it). If the helper is blocked or fails, provide the safe reason/stage and a redacted error excerpt, not raw full logs, environment variables or secrets. This helper checks ordinary Git cleanliness and the expected HEAD before and after every successful stage. It invokes fixed source/unit/desktop/GUI/fixture-process/Genesis/recovery checks without packaging, network provisioning or account setup. GUI is explicitly skipped on non-Windows; recovery is required on both platforms. A receipt without the recovery stage is not evidence of the new recovery check. It does not isolate arbitrary code, authenticate commits or receipts, detect all ignored/hidden changes or contain subprocess descendants. Use only a trusted, clean development checkout and separate account. Do not place an in-repo virtual environment or local private data there; if Git reports changes, inspect rather than automatically removing them. Full Windows packaging and independent acceptance remain separate gates.
- [ ] If you prefer the already configured Codex Cloud, confirm repository access and existing usage entitlement before delegating scoped tasks. Use a dedicated workspace and review branch. A local Codex session can inspect AGENTS.md and run the above helper. Chat access to the GitHub connector does not grant access to the owner's terminal. Do not run a persistent self-hosted Actions runner on the public repository, provide session URLs, share tokens, or disable approval controls. Codespaces is optional: check https://github.com/settings/billing and included compute/storage; stop the Codespace when not using it, and do not provision paid resources. No new subscription is necessary.

## Phase 2 — owner acceptance of the interface

- [ ] Download the latest verified unsigned preview from the sprint report. For the baseline at acf398d30f4d2d132eaeb10e2e5cd19a5ea64cca use https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47481946800/artifacts/15916309877 . Verify the downloaded ZIP against the published Actions artifact digest or packaged SHA256.txt for the extracted EXE. Do not turn off Windows security or bypass a warning you cannot verify.
- [ ] For a reviewed v3 preview, follow the pinned owner packaged smoke receipt in [LAUNCH_ACCEPTANCE.md](LAUNCH_ACCEPTANCE.md#owner-packaged-preview-smoke-receipt-e17e31e38e40-2026-12-15). Use the dedicated offline account and independently recorded CI pins; share only the NEXUS_OWNER_PREVIEW line. A passing receipt does not establish release acceptance. On failure or timeout stop and inspect before retry.
- [ ] Open the preview using a separate test Windows account or otherwise isolated non-commercial test environment. Inspect Home, Accounts, Licensing, Reports and Help; test tab navigation, Emergency Halt, offline resume and synthetic licensing records. Report only version/commit, observed problem, expected behavior, and a redacted screenshot if useful. Do not connect production credentials or start live outreach, bids or other commitments.
- [ ] Provide the hardware capacity needed for local AI: CPU model, RAM, GPU model and dedicated VRAM, free fixed-drive space. Task Manager > Performance is enough. Optional existing tools/Measure-NexusHardware.ps1 takes a local model directory and emits a limited capacity report; review it before sharing and use normal Windows execution policy. No driver install or model download until hardware and license/worker admission are reviewed.

## Phase 3 — establish public business authority

- [ ] Sign in at https://sam.gov/ and check the existing entity record: active registration, registration purpose, expiration, CAGE, UEI, NAICS/PSC and registered role. A CAGE code alone is not contracting authorization. Send only a status summary (active/inactive, renewal due date if comfortable, selected business categories), not account identifiers or private documentation.
- [ ] Retrieve the existing Public API Key locally at https://sam.gov/workspace/profile/account-details . Use public-read access only, following https://open.gsa.gov/api/entity-api/ and the source rate limits. If the tested application Accounts > SAM connection is available, use that protected local entry only; test the approved public read path. The API key must never be pasted into a conversation or source code. Official entity verification is a future adapter; a saved key is not issuer confirmation.
- [ ] Keep current qualification records in the local Licensing workspace only after confirming their scope and dates. The current registry encrypts metadata via DPAPI and records hashes of selected evidence; it does not yet encrypt or retain complete original documents. Use local synthetic records for initial testing. Do not assume real estate or other regulated authority; do not purchase a license merely because proposed historical demand is high.
- [ ] Review previously connected business email only when the application offers the appropriate read-only test. If read access works, no further OAuth approval is needed for this phase. Use a dedicated development mailbox, never broad mail or send permissions. A DocuSign sandbox can be considered after draft/document workflows are verified; no actual signature authority or banking connection is needed now.

## Phase 4 — authorize only audited components and a supervised pilot

- [ ] Review proposed pinned local workers after engineering provides compatibility, licensing, hash, cost, security, and owned-fixture benchmark evidence. Prioritize local document intelligence (Docling), identity matching and local reasoning (llama.cpp and separately reviewed model weights). Do not install whole repositories or trust arbitrary upstream instructions. Use standard-library and free public API adapters first. Keep network, cost, and file access scope bounded.
- [ ] Set the initial pilot to research-only / draft-only, with no inventory, no client funds, no real communication, no contract acceptance. Select one initial commercial market and review a synthetic workflow from Scout discovery through qualification, Council, Atlas, draft correspondence and simulated settlement. Actual eligibility, contract-specific rules and compensation arrangements require independent professional review.
- [ ] Review the consolidated release candidate, independently verified security, documented backup/restore and emergency stop behavior, legal/authority controls, costs, and each release gate. Approve only the exact demonstrated capabilities. Do not enable live actions or commit money until separately and explicitly authorized under the applicable legal requirements. Keep real estate brokerage, other regulated activities, signatures, payments and binding offers off by default.

## Responsibilities and feedback

Owner: account access and legitimate consent, Windows/environment tests, hardware details, business/qualification verification and final decisions. Engineering: repository implementation, regression, CI, dependencies, isolated workers, security evidence, roadmap, and packaging. Current GitHub/Linear are operational; no new cloud service required. Vercel, Supabase, Railway and optional tools remain deferred unless a specific reviewed use fits an existing free allowance.

Send only: test receipt; hardware capacity summary; non-sensitive registration status; redacted UI issue reports. Never send tokens, license numbers, bank information, session URLs, passwords or actual documents into public GitHub. If any step requires a payment or higher privileges, stop and review first.
