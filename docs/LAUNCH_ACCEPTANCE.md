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
