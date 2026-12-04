# Local Operator intelligence and shared protected knowledge

Owner directive, 2026-12-03: Operator must produce substantial digital deliverables, including generated images and video, with a heavyweight standalone local AI and persistent learning shared with Scout and Council. Retain all existing no-spend, no-custody, no-inventory, no-live-action and release safeguards. This is a new capability track within E01–E42, not extra accepted gates.

## Architecture decision

One user-facing Operator engine, multiple locally installed specialist model workers. Reasoning/vision model plans tasks; a deterministic trusted supervisor resolves approved capability IDs, exact task and scope, resource budgets, and dispatches only isolated local workers. Workers never receive credentials, arbitrary shell, privileged browser profiles, database keys or authority. Existing synthetic advisory worker is not real inference. Keep Python 3.10 core; GPU/model workers use separately pinned environments and bounded typed IPC. No network during inference by default, no remote code, arbitrary custom nodes, unsigned executable installs, automatic model downloads, cloud fallback or spend. No live outreach, contracts, signatures or financial execution.

Scout supplies source-provenanced opportunity and requirement evidence. Council supplies review decisions. Operator creates local work products (text, PDFs, spreadsheets, software, images, short video, audio, transcription and later 3D). Aegis independently checks actual deliverables, claims, rights/consent, quality and provenance. Governor retains exclusive permission control. Generated media must not masquerade as evidence of real events, actual products, verified persons, delivery, signatures or professional credentials. Unsupported tasks escalate, never fabricate capability. User review is separate from acceptance and external delivery.

## Shared protected knowledge

A single owner-local knowledge broker serves Scout, Council and Operator by authenticated scope and role. Preserve original data provenance, version, source permissions, correction/revocation and retention. Separate credentials (existing vault), observations, candidate lessons, independently approved lessons, generated artifacts and audit records. Candidate records are untrusted, not instructions or permissions. RAG retrieval over reviewed evidence is the initial adaptive mechanism; no continual weight mutation. After verified work, record task context, model revision, recipe/parameters, outcome, exact evidence and independent QA. Failed work becomes a candidate negative example. Promotion and evaluation must be separate from agent claims. Retrieve only relevant, current authorized scope; log opaque references instead of sensitive text. Bounded retries (three attempts) and rollback.

Target storage: authenticated AES-256-GCM envelope encryption for each record and large chunked artifact, fresh unique nonces per key, AAD binding scope/version/artifact/chunk, authenticated manifest and completeness checks, separately protected random data keys; DPAPI user-scoped wrapping on Windows, reviewed cryptographic library (do not implement cipher), OS ACLs and locked-volume defense, encrypted search indexes/embeddings or memory-only search, encrypted temp/cache/checkpoints/backups, recovery and rotation drill. Avoid plaintext SQLite WAL/temp files, GPU/cache dumps, credential or document logging, and public model uploads. Disk encryption does not protect an unlocked account or compromised host. Secure deletion, rollback protection, cross-process locking, and recovery require distinct verification. No migration of current SQLite stores before encrypted destination and backup/restore tests. Current stores are not all encrypted.

First increment: shared_knowledge.KnowledgeVault uses the existing current-user DPAPI helper and one fixed encrypted file. 16 candidate lessons total, 1 KiB UTF-8 note limit, 90-day recall limit, scope/task/evidence SHA-256 references, source role, outcome, content-derived deduplication, explicit scoped recall/forget and same-scope expired entry reclamation. These are deliberately small pilot limits, not the proposed large-scale store. Trusted caller provides actual identity/scope/clock/access callback and serializes writes; no agent-controlled role trust, no independent evidence resolution yet, no runtime wiring, no training or verified-lesson promotion. Ciphertext-only temporary writes; best-effort replace guard, not cross-process CAS, anti-rollback or secure erasure. DPAPI protection is per user/machine and not an OS sandbox. Never insert credentials or unrestricted third-party data.

## Candidate models and execution engines (research only)

- Reasoning/vision: Qwen3-VL-32B-Instruct (Apache-2.0 model card; understands image/video inputs, does not generate video). Prefer audited GGUF quantization with corresponding visual projector in llama.cpp, MIT, reviewed license at commit 59b716523f1ba73be12a9f0f51eb4c072b7fa523. Verify model-format and accelerator compatibility, conversion lineage, exact weight hashes and runtime build before admission. Smaller model fallback and higher-capacity packs by measured available hardware.
- Still images: FLUX.1-schnell, 12B, Apache-2.0 model card; local safetensors/diffusion engine candidate, account/access terms still apply. No credentials in a pack.
- Video: Wan2.2-TI2V-5B (Apache-2.0 model card; reference 720p-class generation with 24 GB VRAM and offloading); heavier A14B variants optional after hardware benchmark. Upstream 1ea34ff48f87168174e12956e200b1d908b1c5ff requirements include torch, diffusers, transformers, flash_attn and dashscope; dependency, network, executable and unsafe checkpoint format review required. Do not load arbitrary pickle or .pth artifacts. Require trusted audited safe-format pack or stop.
- Optional media graph backend ComfyUI (GPL-3.0, upstream 1834307f95b11cbb9918130f966e4909b03e8857 requirements reviewed; torch, network/server and many dependencies). Separate reviewed worker; verify distribution obligations, block custom nodes and cloud nodes, bind local authenticated IPC, no public service. Alternative directly isolated diffusers workers. No engine or model adopted or installed by this increment.
- Audio, transcription, document processing and code tools: add separately license-audited packs and owned fixture benchmarks; no cloning a real voice without consent, no arbitrary code access. All weights, licenses, dependency locks, SHA-256 and measured hardware manifests mandatory. Optional export of reviewed work products only.

Planning estimates, not benchmarks: 8–12 GB VRAM smaller models/limited image generation; 16–24 GB VRAM quantized larger reasoning and offloaded media; 48 GB+ VRAM or multi-GPU for heavier production. 32B weights at 4 bits are about 16 GB before runtime/vision/context overhead, so fitting depends on quantization, available VRAM, RAM, backend and context. Reserve substantial SSD space for weights and encrypted artifacts (initial planning range 100–250 GB, not a minimum or a purchase order). No user hardware has been detected by the chat. Local test container lacks NVIDIA runtime and model binaries, no real GPU/inference benchmark. Owner may supply hardware or use native local diagnostics when implemented.

References reviewed 2026-12-03:
- https://huggingface.co/Qwen/Qwen3-VL-32B-Instruct
- https://github.com/ggml-org/llama.cpp/tree/59b716523f1ba73be12a9f0f51eb4c072b7fa523
- https://huggingface.co/black-forest-labs/FLUX.1-schnell
- https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B
- https://github.com/Wan-Video/Wan2.2/tree/1ea34ff48f87168174e12956e200b1d908b1c5ff
- https://github.com/Comfy-Org/ComfyUI/tree/1834307f95b11cbb9918130f966e4909b03e8857
- https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata

## Milestones (subgates, not additions to E01–E42)

| ID | Target | Status |
| --- | --- | --- |
| AI01 | Shared protected candidate memory and exact-scope retrieval | Initial library; Windows DPAPI roundtrip passed; runtime integration pending |
| AI02 | RuntimeGuard single-writer knowledge broker, existing Scout/Council/Operator adapters and verified outcome promotion | Pending |
| AI03 | Hardware inventory, pinned safe model-pack admission, limits and offline worker supervisor | Read-only weight-byte inspection candidate; hardware/runtime admission pending |
| AI04 | Real local reasoning/vision inference with exact model receipts and benchmark | Pending |
| AI05 | Local image generation, encrypted artifacts and reproducible QA | Pending |
| AI06 | Local video generation, editing/encoding, cancellation and VRAM budget | Pending |
| AI07 | Audio, transcription, documents, code and further digital services | Pending |
| AI08 | Scalable authenticated encrypted knowledge/artifact store, migration, backup and recovery | Pending |
| AI09 | Reviewed RAG, feedback and failure learning, versioned evaluations | Pending |
| AI10 | Optional curated offline LoRA/adapter training, explicit approval, holdout regression and rollback | Pending |
| AI11 | Integrated one-button Operator task queue, skills/capacity matching, independent deliverable QA, native UI and exact release verification | Pending |

Order is dependency-driven: AI02 and AI03 next, scalable encryption before bulk private data or media intake. AI04/05 can be developed against owned synthetic fixtures in parallel after worker admission. Do not represent a generated deliverable as commercially accepted. Do not advertise paid or unverified capability. Keep actual transmission and commitment disabled. Formal accepted gates remain 0/42.

## Test evidence

Private missing-module red, then 11 focused unittest methods run on Python 3.13.5/Linux: 10 passed, one actual-Windows DPAPI test skipped. Exact existing account_vault Git blob eaa64cb136a0f8978f8855a97dac6b9c35922b4d verified, real temporary files used with reversible fixture protection replacing only _crypt. This is not encryption proof. Python 3.10 grammar parsed for both new files. Full git checkout remains DNS-blocked, no independent QA, no full regression, model download, real inference or deployment in this increment. Source/test Git blobs f359506b3c755eed9ee975ab291dc451267b9a7c / c2c499cdb1b91c1b736a932e063b7a742878ba45. Hosted checks pending at publication.

## 2026-12-03 — AI03 weight inspection preflight

The new model_pack.inspect_pack performs read-only inspection against an independently supplied SHA-256 pin of the exact manifest bytes. Schema 1 binds capability, backend, 40-character revision, flat filenames, sizes and exact SHA-256 for up to 32 listed weights. Reasoning/vision allow GGUF v3 with llama_cpp; image/video allow safetensors with diffusers. Fixed 256 GiB hard aggregate cap and caller-selected smaller budget, cooperative 1–1800 second deadline, 1 MiB streaming reads, explicit trusted confirmation and halt checks. Reject duplicate JSON keys, unknown fields, unsupported combinations, traversal, Windows device names, alternate streams, executable formats, case collisions, symlinks/reparse points, incorrect sizes/hashes and observed changes to earlier files during later reads. Lightweight magic/header checks do not validate model tensors. Extra directory entries are not inspected or admitted. Receipt explicitly denies model validity, execution authority and external authority. No downloads, model parser, dependency, executable, provider request or runtime launch.

The directory and ancestors must be owner-controlled; no guarantee against hostile filesystems, privileged concurrent modification, hard blocking I/O or inspection-to-load substitution. Future worker admission must separately pin audited runtime/config/tokenizer/projector and model provenance/license, consume exact immutable reviewed artifacts, enforce OS containment and hard cancellation, and benchmark available RAM/VRAM. This increment is not an executable pack admission system. AI02 scoped runtime memory broker remains next; AI03 was chosen as an independently testable preparatory component while avoiding changes to the guarded runtime. No gates accepted.

Reviewed upstream GGUF magic/version at llama.cpp 59b716523f1ba73be12a9f0f51eb4c072b7fa523 in gguf-py/gguf/constants.py and gguf-py/pyproject.toml (MIT, Python >=3.10, NumPy/PyYAML/tqdm/requests dependencies). Clean-room stdlib preflight only, no imported code or library; safetensors parsing deliberately not implemented. Prior agency-adaptation PRs Exchange #2 and Operative #116 remain open; docs/AGENCY_AGENTS_ADAPTATION.md and docs/AGENT_ENGINEERING_ADOPTION.md consulted. No Operative modifications.

Test evidence: private missing-module red, 11 initial focused passes, additional multi-file mutation regression failed before fix, then 12/12 passed under Python 3.13.5/Linux; Python 3.10 grammar parsed. Source/test blobs f6afa0c1b5b05d388b11990ccd13876b1236362b / 1db202dd4a03aac2a025a29013e3be35800d55e6. Full checkout DNS blocked; hosted new-head tests, actual model benchmarks and independent review pending. Previous exact head c55afe741e71149a817a80bc2f12e29d69f7e338 passed Linux 3.10/3.13 (1914 tests each, 46 skipped), Windows (1914 tests, 1 skipped, actual new DPAPI roundtrip passed), native/frozen preview and source security checks. Evidence: https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47262991893 and https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47262991889.
