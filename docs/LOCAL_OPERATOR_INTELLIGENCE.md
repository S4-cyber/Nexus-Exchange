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
| AI01 | Shared protected candidate memory and exact-scope retrieval | Initial library; local fixtures passed, Windows and integration pending |
| AI02 | RuntimeGuard single-writer knowledge broker, existing Scout/Council/Operator adapters and verified outcome promotion | Pending |
| AI03 | Hardware inventory, pinned safe model-pack admission, limits and offline worker supervisor | Pending |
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
