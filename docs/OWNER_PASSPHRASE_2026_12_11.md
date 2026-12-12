# E36 / E19 / E38 — Local passphrase verification candidate (2026-12-11 Pacific)

Candidate on draft PR #120, predecessor 234bdd3af45763187cc5a02bcb3b7bab1b4b572b. Frozen PR #121 unchanged. Formal main acceptance remains 0/42.

## Scope and design

The previous owner review coordinator consumes a trusted identity observation, but does not verify a secret itself. This increment adds a local, standard-library verifier for a single explicitly enrolled opaque subject. It is deliberately not wired into the desktop, RuntimeGuard, a cloud provider, enrollment flow or action admission. A match is evidence of knowledge of the enrolled passphrase, not proof of legal identity or commercial authority.

- Use Python hashlib.scrypt (N=2^17, r=8, p=1, 32-byte output, 32-byte random salt; maxmem 256 MiB) and hmac.compare_digest. Parameters follow the [OWASP password storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html); no new package or cryptographic primitive.
- Explicit enrollment creates a new private SQLite file exclusively; missing or corrupt state denies and existing files cannot be overwritten. The caller must provide an OS-protected, trusted directory; Windows ACL validation and enrollment ownership are not implemented.
- Verify bounded UTF-8 input (15–256 code points, exact encoding, no silent normalization); use a write transaction to serialize verification and persist consecutive completed failures before reporting denial. Three failures lock the store, success before lockout resets the counter. There is no reset or recovery path in this candidate. No passphrase, reversible secret, or session token is stored. Python strings cannot reliably be zeroed.
- Reject malformed schema, noncanonical field types, wrong subject, missing state, and storage/KDF errors. No privileged file-tamper, deletion, replacement or rollback protection; a copied verifier remains vulnerable to offline guessing. A crash before commit is not counted as a completed failure. The permanent lockout is a deliberate conservative prototype decision and must not be exposed to the owner without a reviewed recovery flow.

## Observed evidence

- Predecessor exact-head [Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48928643245), [PR Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48928643254), [push Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/48928637439) all completed successfully. Job logs: 3,220 methods in each environment, 2 Windows skips and 86 skips per Python matrix job.
- Private TDD red: missing-module import error; green: six methods passed in 7.167 seconds on Python 3.13 with real scrypt parameters, actual SQLite files, and competing thread connections. Python 3.10 grammar checked. Tested source and test blob SHAs: b5fc7a6429b63055ef5fb20335833b6144bd1a71 and e78b221b910e8981464b07c60971d36c638cf497. Full local checkout DNS failure; hosted successor CI and independent review pending.
- Existing package inventory: 254 Python modules plus desktop.py before this increment, 256 application Python files after it. This reaches the existing source-tripwire cap; do not increase or bypass it silently. Consolidate into existing modules or explicitly review a future inventory-cap change.
- Operative #116 at ada0ffaf72cb971b3469ca34ef097a213acb7730 reviewed read-only: handoff reference counting is not authentication; no port. Exchange #2, adaptation and H01–H08 documentation, pinned agency-agents MIT license and Mem0 dependency manifest reviewed. No dependencies imported. Vercel Hobby and Supabase Nexus project inspected read-only. No cloud writes, additional spend or live commercial actions.

## Next

Integrate a trusted owner-only enrollment and recovery ceremony with protected Windows storage, then bind successful passphrase verification to the exact current enabled authorization generation and a fresh one-use login before passing it to the existing review coordinator. Compare with OS-backed authentication before choosing a production provider; verify native Windows KDF behavior, cross-process revocation and actual action admission. Independent review and owner-machine recovery testing remain required. No E36 or other release gate is accepted.
