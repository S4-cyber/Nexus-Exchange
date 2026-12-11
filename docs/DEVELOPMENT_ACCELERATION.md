# Development acceleration and component reuse (2026-12-04)

## Highest priority: an executable workspace, not another orchestration framework

The public Exchange GitHub repository and Linear are connected. Local Python 3.13.5 is available to this sprint but full git checkout fails because github.com cannot resolve in its sandbox. Do not send tokens, private documents, license numbers, or session links in chat, commits or logs. The owner can run Codex in a local Windows checkout (separate review worktree and development-only OS account if possible) or the already reported Codespace, with workspace-only writes, normal approval prompts and no access to commercial vaults. GitHub CLI can open the existing Codespace with `gh codespace list` and `gh codespace ssh -c NAME`, run only with owner-confirmed included quota and a stop-at-budget cap. This chat cannot operate an arbitrary owner's terminal or SSH merely because a Codespace exists. Keep existing public standard GitHub-hosted CI; do not attach a persistent personal self-hosted runner to the public repo. Build and verify locally first, publish one coherent batch. Review all diffs and commands, no blanket network or host permission.

Primary references: https://docs.github.com/en/codespaces/developing-in-a-codespace/using-github-codespaces-with-github-cli ; https://docs.github.com/en/codespaces/troubleshooting/troubleshooting-included-usage ; https://docs.github.com/en/actions/reference/security/secure-use ; https://developers.openai.com/codex/cli .

## Composable architecture

Retain deterministic Python 3.10 core, native GUI, Governor, evidence journal, exact identity and local vault. Keep third-party workers optional, out-of-process, version/hash-pinned, input/output schema checked, no credentials, no arbitrary code, network denied by default, bounded time/size and independently verified results. Never let matching, document extraction or AI output authorize a commercial action. Integration priority: source normalization and issuer evidence, read-only candidate matching, document extraction, actual reasoning worker, then constraint optimization as data scale justifies it. Local FTS5 can be evaluated first using public fixtures and parameterized queries; do not persist private text or embeddings in an unencrypted index. Preserve three-attempt ceiling.

## Pinned reconnaissance — references only, not approved or installed

| Repository | Exact reviewed revision, observed license and files | Decision |
|---|---|---|
| [Ruff](https://github.com/astral-sh/ruff/tree/a99c87125c84166b5abdefc3929bc0fd62f7f95b) | a99c87125c84166b5abdefc3929bc0fd62f7f95b; MIT; LICENSE, pyproject.toml, Cargo.toml. Python >=3.7 wrapper, Rust/maturin build | High development priority: isolated pinned dev wheel after hash/security review, targeted non-mutating lint on changes; no bulk formatting or runtime dependency. |
| [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz/tree/9eda587d993b86f04ba2433d4e07ddcb1a2b851a) | 9eda587d993b86f04ba2433d4e07ddcb1a2b851a; MIT; LICENSE, pyproject.toml, CMakeLists.txt. Python >=3.11 at this revision, C++/scikit-build, Taskflow/build fetches | Candidate generation only. Retain exact IDs and benchmark stdlib baseline first; separate >=3.11 worker or audit compatible release; no fuzzy auto-confirmation. |
| [Docling](https://github.com/docling-project/docling/tree/a0bd0155522ad8d058d78a642f65b7fb4335a652) | a0bd0155522ad8d058d78a642f65b7fb4335a652; MIT; LICENSE, pyproject.toml. Python >=3.10, pydantic, optional torch, OCR and other model dependencies | Separate offline document worker; audit model weights, transitive packages, parser attack surface and hardware before installing; retain exact page/section citations and source hashes, no cloud uploads. |
| [OR-Tools](https://github.com/google/or-tools/tree/8dc64bbc69a739c55a2fa40a2ec5c18345acee7b) | 8dc64bbc69a739c55a2fa40a2ec5c18345acee7b; Apache-2.0; LICENSE, CMakeLists.txt, native solver build options | Defer dependency: current 24-row qualification model can use pure Python set coverage. Later benchmark constrained allocation with separately audited native solver distribution. |

These are license and manifest reconnaissance only; implementation-level source, release/wheel compatibility, maintenance history, transitive vulnerability/license audit and benchmark remain required. No upstream prompts executed, code copied or dependencies installed. Existing pinned llama.cpp, OCDS, Mem0 and other references remain governed by existing adoption documents. Hypothesis, pip-audit, Gitleaks and Syft are additional dev-only candidates, not new admitted dependencies. No new paid services.

## Public-source priorities

- SAM public opportunities and Entity Management public section only: https://open.gsa.gov/api/get-opportunities-public-api/ and https://open.gsa.gov/api/entity-api/ . Existing CAGE, UEI, registration status, scope and API key role are different things. Owner can check active registration and public-read API key locally. Public entity rate limits depend on role. Do not request CUI, tax or bank data; never publish keys.
- USAspending https://api.usaspending.gov/ — historical award and obligation intelligence, never active solicitation inference.
- SBA Small Business Search https://www.sba.gov/counseling/how-to-win-contracts/ — potential supplier discovery; use only permitted public access, no assumed bulk API or scraping permission.
- GLEIF https://www.gleif.org/en/lei-data/gleif-api — free public legal entity and ownership search, exact LEI where available, not proof of licensure or qualification.
- SEC EDGAR https://www.sec.gov/search-filings/edgar-application-programming-interfaces — public JSON corporate filings, no API key; obey fair access, rate limits and data minimization.
- GSA Product Service Codes, agency forecasts, state procurement and issuer registers: add one source-specific documented read adapter at a time, after access/terms review; no blanket legal eligibility inference.

## Current connector assessment

GitHub and Linear available. Superpowers TDD/verification skills read. Vercel returned no teams; Supabase no projects; Railway one workspace with zero projects. Plugin directory search returned installed GitHub/Superpowers and optional design/web-building apps; none demonstrated an executable shell into this checkout. No reason to provision unrelated cloud resources or pay for browser/research credits. Figma and Coder are not needed for this offline computation. No new plugins required for the increment. Owner's most effective next action: verify a local development-only checkout can run the full test suite, and provide the commit ID and summary (not secrets); use scoped Codex access rather than broad system authorization. No external commercial permissions granted.


## Owner actions

See the [chronological owner roadmap](OWNER_DEVELOPMENT_ROADMAP.md) and its new pinned clean-checkout local verification helper. Follow the free-first approach and do not share credentials or override safety controls.
