# Offline launch acceptance drill (L3/E32/E38/E40)

This additional acceptance candidate targets PR #115 head
`9e9af9804ae0976b9f2d3a31f8b1d985bee32960`. It supplements the existing 37-check
Genesis diagnostic and source-to-executable parity requirement. No live provider,
actual contract, customer, payment, legal authority or production readiness is tested.
Formal acceptance is not granted by test counts.

## Run from the source checkout

```text
python -m unittest discover -s tests -p test_launch_acceptance.py -v
python -m unittest discover -s tests -p test_operator_lifecycle.py -v
python -m unittest discover -s tests -v
```

The first command runs three network-tripwire controls and two integration tests:

- Two real autonomous Scout cycles against owned fixture provider responses. The
  production archive, shortlist, file-processing and journal paths execute. Verify
  exact JSON-to-CSV output by parsing the actual file, hold a formula-shaped input,
  verify duplicate prevention, cross-check source dashboard finding identities,
  re-open the retained cycle by digest and interrupt a third cycle without replacing
  the last completed report or modifying the output.
- Execute the existing complete Genesis transaction diagnostic and validate its
  canonical report fingerprint with the current executable-proof validator. Reject
  an authority-escalated report even if its content hash has been recomputed.

The second command extends the existing same-plan correspondence/collection test:
reconstruct the actual settled lifecycle from the retained obligation, QA, invoice and
receipt records; verify exact plan and artifact linkage, repeatability, rejection of
stale scope and emergency-halt denial. The synthetic supplier reply does not establish
buyer acceptance or create an obligation.

The network tripwire intercepts common Python DNS/socket/TLS APIs and fails the test
even when application code catches the exception. It is **test-only**, not an OS
sandbox, not an exhaustive network audit and not part of live runtime policy.

## Verify an exact Windows preview

Use only an artifact from a successful trusted CI run. Compare its executable SHA-256
and source provenance against that run's metadata; do not bypass trust warnings.
From its extracted folder, run the existing checks in PowerShell:

```powershell
$p = Start-Process -FilePath .\NexusExchange.exe -ArgumentList '--genesis-self-test' -Wait -PassThru
$p.ExitCode
```

For a build whose source-to-executable parity workflow has succeeded, use:

```powershell
$expected = (Get-Content -Raw .\GENESIS.json | ConvertFrom-Json).report_sha256
$p = Start-Process -FilePath .\NexusExchange.exe -ArgumentList @('--genesis-self-test', "--genesis-expected-sha256=$expected") -Wait -PassThru
$p.ExitCode
```

Zero means the owned diagnostic passed under that build's checks. It is not evidence
that live procurement, external delivery, actual settlement or unattended operation
with real accounts works. Run the existing native GUI and fixture-process checks too.

## Evidence and remaining gates

Baseline PR #115 head `4f0f9357efcda3eef07af27744baff63d22c9154` passed Python
run 47042305274 and Windows run 47042305220 (1,728 tests run, source and frozen GUI
and Genesis checks passed; unsigned artifact 15689326127). Newer exact head `9e9af9804ae0976b9f2d3a31f8b1d985bee32960` passed
Python run 47046601654 and Windows run 47046601681, including the strengthened
source-to-executable Genesis fingerprint comparison (unsigned artifact 15690772617).
The three test-only tripwire controls passed in a local isolated Python 3.13.5
runtime; the complete new integration scenarios and changed same-plan test have not
been run locally because repository checkout is blocked by DNS. New tests require
full exact-head hosted regression and independent QA before acceptance. No production
code or workflow changes are included in this patch.


## Exact v1 diagnostic schema
The verifier now rejects unknown or missing fields even if a report has been
resealed with a matching SHA-256. In particular, a contradictory extra
production/delivery claim cannot ride alongside the fixed false authority
flags. The producer and its 37-check sequence are unchanged. Future schema
extensions require an explicitly reviewed version and validator update.
The digest remains a consistency check, not a signature or proof of authenticity.
The writer must reject an invalid report before creating bundle metadata.
Private isolated tests reproduced the accepted-extra case and passed after
the fix; actual integrated tests and packaged/source parity await candidate CI.


## Independent CI manifest pin (E37/E39/E40)
The verifier now accepts `--manifest-sha256` (Python API:
`expected_manifest_sha256`). Obtain this digest independently from the successful
trusted CI job output, not from the downloaded PREVIEW.json itself. A fully
resealed replacement can otherwise remain internally consistent with copied
commit/tree/run identifiers. The verifier reconstructs the exact manifest from
the actual files, checks it against PREVIEW.json, then compares the reconstructed
payload digest against the independently supplied pin. Both v1 and v2 support
this optional check; require security reports for current previews. It is not a
signature, trusted publisher proof or release approval.

For the verified preceding PR head `a48e4568957c18524d22193425f8be2653b732be`, Windows run
[47112285107](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47112285107) logged the
following observed checkout **merge commit** (distinct from the PR head), tree and
manifest payload digest. After updating to a verifier with the new flag, run
from a trusted source checkout against the extracted previous preview:

```text
python -m nexus_exchange.preview_bundle verify PATH_TO_EXTRACTED_PREVIEW --require-security-reports --commit 82260791071c0e06797c263bd1b8bcf7d811d9b0 --tree 36b32949bbcfb9711c790c1577be332b81faeac1 --run-id 47112285107 --attempt 1 --event pull_request --manifest-sha256 1f0d95a0d39c74c5d83eed09b6730b490fc0dc4bcbc08644d7395e65a66f8608
```

The previous run executed 1,763 tests successfully; artifact
[15723517462](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47112285107/artifacts/15723517462)
remains an unsigned preview. Its logged executable digest is
`98319aebd12d40dcd280fd20f6a60c934ef00ab431ff97b7f3fbbd7e364c95e5`.
These pins are observed CI metadata, not an independently downloaded or verified
archive in this development environment.

Local checkout DNS resolution failed. One isolated test with two subcases
(v1/v2), using a transcribed exact verifier excerpt and synthetic dependency
doubles, failed before the new argument existed and passed after adding it.
Python 3.10 grammar parsing passed for that isolated harness. Full exact module,
real file validation, CLI and security-report regressions are new hosted
verification requirements; no claim of local full-suite or independent QA.


## Exact extracted preview directory (optional strict mode)
For a newly extracted artifact in a dedicated directory with no other files,
use `--strict-directory` in addition to the independent manifest and CI pins.
This rejects unmanifested adjacent files/directories (including a potential
sidecar), missing files, mismatched filename case, nonregular files and Windows
reparse points. It checks the directory before validating the referenced files
and again before returning success. The recognized v1 format has four files;
the v2 format also requires the two security reports. Historical non-strict
verification behavior is unchanged. CI final verification opts into strict mode.
This is a snapshot, not an atomic filesystem lock, signed publisher identity,
or a guarantee against changes after verification. Use a trusted extracted
folder and do not execute unverified contents.

For the successful preceding Windows run
[47122091238](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47122091238)
(1,765 tests run), independently observed manifest pins are:

```text
python -m nexus_exchange.preview_bundle verify PATH_TO_EXTRACTED_PREVIEW --require-security-reports --strict-directory --commit c830a1fa664ce07cc742924e4abd4ca99b94962a --tree b17b303cdcc0ca8bf4952eab260dc4be593baebf --run-id 47122091238 --attempt 1 --event pull_request --manifest-sha256 9563b679953988934ca6cf13352ca2e9d31974556b02bd47736dfae25c2cb46d
```

Use the new verifier from trusted source, not the unsigned artifact itself.
Artifact [15730428316](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47122091238/artifacts/15730428316)
has logged executable SHA-256
`4452b26574c31aefe9bad21cbfa540fa339924cb9db4ded914b575599203cf5d`.
GitHub reports archive digest
`0366d84935aa6af7e43e14ecc0cb3216634096ff5cd1bab0a8b7d8b3bb0bf9de`.
Neither archive nor executable has been downloaded into this environment.
Five isolated helper tests passed locally after a private missing-module red;
full checkout failed DNS, so integrated CLI, v1/v2 and Windows checks await CI.


## Before extraction: independently pinned archive preflight (E37/E39/E40)

Use the trusted source checkout, not code from the downloaded unsigned archive. The new read-only command is intended for the **current v2 six-file preview**. Obtain the ZIP SHA-256 independently from the successful run's GitHub artifact metadata (strip the literal sha256: prefix). Do not obtain the expected digest from the file you are checking. For the preceding verified run [47134309620](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47134309620) and [artifact 15738157681](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/47134309620/artifacts/15738157681), GitHub reported archive digest:

```text
python -m nexus_exchange.preview_archive PATH_TO_DOWNLOADED_ZIP --sha256 b95b7dbd5e68ac3a8d4567079c2c5297112dd2dcc3962c57a2cb20e641c84d53
```

The command checks raw archive bytes before ZIP metadata, bounds declared sizes, rejects unexpected members and never extracts or executes the ZIP. It does not decompress or check member CRCs and is not an extractor, a publisher signature, or proof of commercial/release authority. Use a fresh trusted directory for subsequent extraction, and recheck the extracted files independently. If any step fails, stop; do not bypass warnings or weaken the checks. The digest above is observed GitHub metadata, not a successful local validation of that actual archive.

After extraction, run the existing strict-directory verification with the independently logged pins (the CI checkout merge commit is distinct from the PR head):

```text
python -m nexus_exchange.preview_bundle verify PATH_TO_EXTRACTED_PREVIEW --require-security-reports --strict-directory --commit 165f0ed231c8d28853e55f39f14720dd99a328cf --tree ca1eec85d1aa2d88c69a0966ee20ab52b54bc70b --run-id 47134309620 --attempt 1 --event pull_request --manifest-sha256 b4aec5c58e2cd7b82d0789e05f275ed32b310dc72e6eaee131efc880f304802e
```

The CI log reports executable SHA-256 53c602d17a5c38c49e378de6b87365bfbaa845b36e171b1114d1b81139cef0e6 and 1,771 tests run. The archive checker passed seven isolated owned-fixture tests and matching/mismatching CLI smoke checks locally; full checkout DNS, real artifact validation, integrated CI and owner Windows acceptance remain outstanding for this new code. The preview is unsigned and formal acceptance remains 0/42.

## Explicit owner-machine recovery evidence (E17/E31/E38/E40, 2026-12-15)

The source checkout helper `tools/owner_verify.py` now requires a separate
`recovery` stage invoking the fixed `desktop.py --recovery-self-test` command
on Windows and non-Windows (GUI remains explicitly skipped on non-Windows).
Failure, timeout or checkout drift after this stage cannot produce a passing
receipt. The existing GUI diagnostic also invokes the synthetic recovery
test; this separate stage provides its own named evidence and avoids losing
it when GUI is unavailable. It does not change the receipt format, verify the
frozen executable, authenticate the receipt, exercise real owner data, or
grant release or commercial authority.

Verified predecessor [86d0325](https://github.com/S4-cyber/Nexus-Exchange/commit/86d032559d0619187f624ce35dbc593fcdab6259):
[push Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49492899699),
[PR Python](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49492905878),
[Windows](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49492905882)
all completed successfully; Windows 3574 collected, 3 skipped, 3571 passed,
all four packaged smoke checks passed. CI checkout tree
e092379657c672489d9cc15d4727f4de5b858e39 matches PR head tree.
[Unsigned preview](https://github.com/S4-cyber/Nexus-Exchange/actions/runs/49492905882/artifacts/16856343138)
14948167 bytes, SHA256
90997cdf2a054fc1f3b7b1db4e992f40c5575104a2ede5bfc90a6d024d13d4fa.
Independently downloaded and checked ZIP hash, all six CRCs and executable,
GENESIS, source/security report hashes against hosted metadata. Executable
SHA256 9e0b09ced50e2fc783a216ea339badb4567ace119a19c0327df21480350a5d75.
Never bypass trust warnings; use only an independently reviewed artifact.

For that verified build, after checking the ZIP and extracting to a fresh
trusted development folder, run in PowerShell:

```powershell
$p = Start-Process -FilePath .\NexusExchange.exe -ArgumentList '--recovery-self-test' -Wait -PassThru
$p.ExitCode
```

Zero indicates the owned synthetic drill passed; report the exact revision,
ZIP hash, exit code and any redacted issue. This does not establish recovery
of personal data, production installation, authenticated enrollment or
independent gate acceptance. Keep actual credentials and data out of this
drill and out of public reports.

Private test-first: exact predecessor helper and two test file blob hashes
confirmed; 11-method red suite failed 8 expected assertions/subtests because
the recovery stage was absent. After the stage and environment-fixture
expectation update, 15/15 methods passed in 5.368s including real Git and
synthetic subprocess fixtures; Python 3.10 grammar passed. The new recovery
subprocess itself was not run locally with the full Nexus application:
checkout remains blocked by github.com DNS. Successor hosted regression and
independent owner-machine evidence remain outstanding. Formal gates 0/42.

#120 is 29 commits ahead of frozen #122 (0 behind, 26 changed paths) at
predecessor inspection; #121 and #122 unchanged. #109/#110 and #2 remain
separate review branches. Operative #116 and adaptation guidance inspected
read-only; no port. OCDSkit pinned 00ba6871ca329704cb3a747af64763392561a9cf
BSD-3-Clause license and Python >=3.11 dependency manifest inspected, no
dependency adoption. Vercel linked Hobby projects and Supabase Nexus healthy
observed; no infrastructure writes. Superpowers catalogue empty.
No new spend, credentials, authorization or live actions.

Next: exact-head CI, independently run the owner receipt and frozen preview
diagnostic, then consolidate review branches and complete protected owner
enrollment/recovery and action admission. Do not copy credential stores into
general backups or approve any gate from synthetic test counts.
