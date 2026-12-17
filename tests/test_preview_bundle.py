import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256

from nexus_exchange.preview_bundle import (
    write_bundle,verify_bundle,verify_genesis_self_test,EXE,CHECKSUM,GENESIS,MANIFEST,
    _canonical,_json,_DIAGNOSTIC_FLAGS,_REQUIRED_CHECKS,_DIAGNOSTIC_IDS,
)


def report(**changes):
    # This fixture tests metadata validation; the real diagnostic has its
    # own integration suite and runs in CI during bundle creation.
    result=dict(format="nexus-owned-genesis-diagnostic-v2",mode="OWNED_OFFLINE_FIXTURE_ONLY",
        checks=list(_REQUIRED_CHECKS),external_requests=0,fixture_transport_calls=1,
        restored_database_count=12,correspondence_event_count=1,advisory_attempts=1,
        **{key:sha256(key.encode("ascii")).hexdigest() for key in _DIAGNOSTIC_IDS},
        council_attempts=2,assumption_references=17,independently_verified_assumptions=0,
        modeled_pre_payment_exposure_cents=0,modeled_probability_adjusted_net_cents=12000,
        hypothetical_gross_cents=20000,hypothetical_received_cents=20000,
        hypothetical_outstanding_cents=0,hypothetical_protected_reserve_cents=5000,
        hypothetical_reinvestment_cents=15000,**dict.fromkeys(_DIAGNOSTIC_FLAGS,False))
    result.update(changes)
    return dict(result,report_sha256=sha256(_json(result).encode("ascii")).hexdigest())


class PreviewBundleTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)
        self.exe=b"MZ"+b"owned synthetic executable bytes; not a real PE"
        (self.path/EXE).write_bytes(self.exe)
        self.identity=dict(commit="a"*40,tree="b"*40,run_id=123,attempt=1,event="pull_request")

    def write(self,diagnostic=None,**changes):
        opts=dict(self.identity)
        opts.update(changes)
        return write_bundle(self.path,diagnostic=report() if diagnostic is None else diagnostic,**opts)

    def test_packaged_genesis_requires_complete_report_and_exact_source_digest(self):
        data=report()
        self.assertEqual(verify_genesis_self_test(data),data["report_sha256"])
        self.assertEqual(verify_genesis_self_test(data,expected_sha=data["report_sha256"]),
                         data["report_sha256"])
        for pin in ("0"*64,"",True,"A"*64,"short"):
            with self.subTest(pin=pin),self.assertRaises(ValueError):
                verify_genesis_self_test(data,expected_sha=pin)
        for altered in (report(checks=[]),report(external_requests=1),
                        report(payment_received=True),report(hypothetical_received_cents=1),
                        dict(data,report_sha256="0"*64)):
            with self.subTest(altered=altered),self.assertRaises(ValueError):
                verify_genesis_self_test(altered)

    def test_packaged_advisory_proof_cannot_be_omitted_or_relabelled(self):
        without_advisory=[s for s in _REQUIRED_CHECKS if "ADVISORY" not in s]
        for changes in (dict(format="nexus-owned-genesis-diagnostic-v1"),
                        dict(checks=without_advisory),dict(advisory_attempts=True),
                        dict(advisory_attempts=2),dict(model_executed=True),
                        dict(advisory_review_sha256="invalid"),dict(advisory_review_sha256="0"*64)):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                verify_genesis_self_test(report(**changes))

    def test_exact_v2_schema(self):
        data=report()
        self.assertEqual(verify_genesis_self_test(data),data["report_sha256"])
        for changes in (dict(production_ready=True),dict(send_enabled=True),dict(extra=False),
                        dict(metadata={"external_authority": True})):
            with self.subTest(changes=changes),self.assertRaisesRegex(ValueError,"schema"):
                verify_genesis_self_test(report(**changes))
        for key in ("restored_database_count","mode","hypothetical_gross_cents","external_authority"):
            altered={k:v for k,v in data.items() if k not in (key,"report_sha256")}
            altered["report_sha256"]=sha256(_json(altered).encode("ascii")).hexdigest()
            with self.subTest(missing=key),self.assertRaisesRegex(ValueError,"schema"):
                verify_genesis_self_test(altered)

    def test_consistent_bundle_and_explicit_external_build_pins(self):
        value=self.write()
        self.assertEqual(value,verify_bundle(self.path,expected_commit="a"*40,
                                           expected_tree="b"*40,expected_run=123))
        self.assertEqual(value["executable"]["sha256"],sha256(self.exe).hexdigest())
        self.assertEqual((self.path/CHECKSUM).read_bytes(),(sha256(self.exe).hexdigest()+"\n").encode())
        for flag in ("signed","publisher_authenticated","production_ready","release_eligible",
                     "external_authority","actual_revenue_verified"):
            self.assertIs(value[flag],False)
        for pins in (dict(expected_commit="c"*40),dict(expected_tree="d"*40),dict(expected_run=124)):
            with self.assertRaises(ValueError):
                verify_bundle(self.path,**pins)

    def test_independent_manifest_pin_rejects_self_consistent_replacement(self):
        original=self.write()
        pin=original["manifest_sha256"]
        self.assertEqual(original,verify_bundle(self.path,expected_manifest_sha256=pin))
        for invalid in ("",True,"A"*64,"0"*64,"short"):
            with self.subTest(pin=invalid),self.assertRaises(ValueError):
                verify_bundle(self.path,expected_manifest_sha256=invalid)
        # A different owned synthetic executable can be bundled with the same
        # asserted build identity and internally consistent checksums.
        for name in (CHECKSUM,GENESIS,MANIFEST):
            (self.path/name).unlink()
        (self.path/EXE).write_bytes(self.exe+b"replacement")
        replacement=self.write()
        self.assertNotEqual(replacement["manifest_sha256"],pin)
        self.assertEqual(replacement,verify_bundle(self.path,expected_commit="a"*40,
                         expected_tree="b"*40,expected_run=123,expected_attempt=1,
                         expected_event="pull_request"))
        with self.assertRaisesRegex(ValueError,"manifest pin mismatch"):
            verify_bundle(self.path,expected_manifest_sha256=pin)

    def test_strict_directory_rejects_unmanifested_sidecars(self):
        original=self.write()
        pin=original["manifest_sha256"]
        self.assertEqual(original,verify_bundle(self.path,strict_directory=True,
                                               expected_manifest_sha256=pin))
        extra=self.path/"unmanifested.bin"
        extra.write_bytes(b"owned synthetic sidecar")
        self.assertEqual(original,verify_bundle(self.path,expected_manifest_sha256=pin))
        with self.assertRaisesRegex(ValueError,"layout"):
            verify_bundle(self.path,strict_directory=True,expected_manifest_sha256=pin)
        extra.unlink()
        for invalid in (1,None,"true"):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                verify_bundle(self.path,strict_directory=invalid)

    def test_executable_tamper_even_with_rewritten_checksum(self):
        self.write()
        altered=self.exe+b"changed"
        (self.path/EXE).write_bytes(altered)
        (self.path/CHECKSUM).write_text(sha256(altered).hexdigest()+"\n",encoding="ascii",newline="")
        with self.assertRaises(ValueError):
            verify_bundle(self.path)

    def test_scoped_diagnostic_evidence_is_required(self):
        for diagnostic in (report(scout_review_scope_sha256="invalid"),
                           report(checks=[x for x in _REQUIRED_CHECKS if x!="SCOPED_PROVENANCE_RECOVERED"])):
            with self.subTest(diagnostic=diagnostic),self.assertRaises(ValueError):
                self.write(diagnostic=diagnostic)
        self.assertFalse((self.path/MANIFEST).exists())

    def test_exact_sequence_includes_correspondence_and_recovery(self):
        checks=list(_REQUIRED_CHECKS)
        for altered in (checks[1:],checks[::-1],checks+["UNEXPECTED"],
                        [x for x in checks if x!="DURABLE_CORRESPONDENCE_HISTORY"]):
            with self.subTest(altered=altered),self.assertRaises(ValueError):
                self.write(report(checks=altered))
        self.assertFalse((self.path/MANIFEST).exists())

    def test_all_provenance_ids_and_restored_history_required(self):
        for key in _DIAGNOSTIC_IDS:
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.write(report(**{key:"missing"}))
        for changes in (dict(correspondence_event_count=True),dict(correspondence_event_count=0),
                        dict(restored_database_count=0),dict(restored_database_count=True),
                        dict(restored_database_count=65),
                        dict(correspondence_head_sha256=report()["correspondence_thread_id"])):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                self.write(report(**changes))
        self.assertFalse((self.path/MANIFEST).exists())

    def test_external_attempt_and_event_pins(self):
        expected=self.write()
        self.assertEqual(expected,verify_bundle(self.path,expected_attempt=1,
                                               expected_event="pull_request"))
        for pins in (dict(expected_attempt=2),dict(expected_attempt=True),
                     dict(expected_event="push"),dict(expected_event="unknown")):
            with self.subTest(pins=pins),self.assertRaises(ValueError):
                verify_bundle(self.path,**pins)

    def test_diagnostic_and_manifest_tampering(self):
        self.write()
        original=(self.path/GENESIS).read_bytes()
        (self.path/GENESIS).write_bytes(_canonical(report(payment_received=True)))
        with self.assertRaises(ValueError):
            verify_bundle(self.path)
        (self.path/GENESIS).write_bytes(original)
        manifest=json.loads((self.path/MANIFEST).read_bytes())
        manifest["signed"]=True
        (self.path/MANIFEST).write_bytes(_canonical(manifest))
        with self.assertRaises(ValueError):
            verify_bundle(self.path)

    def test_invalid_diagnostic_precedes_metadata_writes(self):
        for data in (report(external_requests=1),report(checks=[]),report(funds_available=True),
                     report(hypothetical_reinvestment_cents=15001),report(production_ready=True),
                     dict(report(),report_sha256="0"*64)):
            with self.assertRaises(ValueError):
                self.write(data)
        for name in (CHECKSUM,GENESIS,MANIFEST):
            self.assertFalse((self.path/name).exists())

    def test_no_overwrite_and_invalid_build_metadata(self):
        for changes in (dict(commit="main"),dict(run_id=True),dict(event="unknown"),dict(attempt=0)):
            with self.assertRaises(ValueError):
                self.write(**changes)
        result=self.write()
        with self.assertRaises(ValueError):
            self.write()
        self.assertEqual(result,verify_bundle(self.path))

    def test_missing_and_noncanonical_metadata(self):
        self.write()
        manifest=(self.path/MANIFEST).read_bytes()
        for raw in (b'{"x":1,"x":2}\n',manifest+b"\n",b"x"*65537):
            (self.path/MANIFEST).write_bytes(raw)
            with self.assertRaises(ValueError):
                verify_bundle(self.path)
        (self.path/MANIFEST).write_bytes(manifest)
        (self.path/CHECKSUM).unlink()
        with self.assertRaises(ValueError):
            verify_bundle(self.path)

    def test_executable_header_check_and_symlink(self):
        (self.path/EXE).write_bytes(b"not windows")
        with self.assertRaises(ValueError):
            self.write()
        target=self.path/"other.bin"
        target.write_bytes(self.exe)
        (self.path/EXE).unlink()
        try:
            (self.path/EXE).symlink_to(target)
        except OSError:
            self.skipTest("symlinks unavailable on runner")
        with self.assertRaises(ValueError):
            self.write()


    def security_files(self):
        from test_preview_security import reports, seal
        from nexus_exchange.release_security import PACKAGER
        from nexus_exchange.preview_security import BUILD_REPORT, SOURCE_REPORT
        build,source=reports()
        build["distributions"]=[dict(name=k,version=v,license_expression_hint=None,
                                      license_metadata_hint=None) for k,v in sorted(PACKAGER.items())]
        (self.path/BUILD_REPORT).write_bytes(seal(build))
        (self.path/SOURCE_REPORT).write_bytes(seal(source))
        return build,source

    def test_security_bound_bundle_and_required_policy(self):
        from nexus_exchange.preview_security import BUILD_REPORT, SOURCE_REPORT
        self.security_files()
        value=self.write(require_security_reports=True)
        self.assertEqual(value["format"],"nexus-windows-preview-bundle-v2")
        for name in (BUILD_REPORT,SOURCE_REPORT):
            raw=(self.path/name).read_bytes()
            self.assertEqual(value["security_reports"][name]["sha256"],sha256(raw).hexdigest())
        self.assertEqual(value,verify_bundle(self.path,require_security_reports=True,
                         expected_manifest_sha256=value["manifest_sha256"]))
        with self.assertRaisesRegex(ValueError,"manifest pin mismatch"):
            verify_bundle(self.path,require_security_reports=True,expected_manifest_sha256="0"*64)
        self.assertFalse(value["publisher_authenticated"])
        self.assertEqual(value,verify_bundle(self.path,require_security_reports=True,
                         strict_directory=True,expected_manifest_sha256=value["manifest_sha256"]))
        extra=self.path/"unexpected-folder"
        extra.mkdir()
        with self.assertRaisesRegex(ValueError,"layout"):
            verify_bundle(self.path,require_security_reports=True,strict_directory=True)
        extra.rmdir()

    def test_packaged_recovery_writer_round_trips_through_standalone_zip_audit(self):
        from zipfile import ZipFile, ZIP_DEFLATED
        from tools.preview_zip_audit import audit_zip

        self.security_files()
        manifest = self.write(require_security_reports=True, recovery_smoke=True)
        with TemporaryDirectory() as out:
            path = Path(out) / "preview.zip"
            with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
                for member in self.path.iterdir():
                    archive.write(member, member.name)
            receipt = audit_zip(path, zip_sha256=sha256(path.read_bytes()).hexdigest(),
                manifest_sha256=manifest["manifest_sha256"], expected_tree="b"*40,
                expected_run_id=123, expected_run_attempt=1,
                expected_checkout_commit="a"*40, expected_event="pull_request")
            self.assertIs(receipt["exact_checkout_pins_checked"], True)
            self.assertIs(receipt["recovery_smoke_declared"], True)
            self.assertEqual(receipt["verified_members"], 6)
            self.assertIs(receipt["release_accepted"], False)
            self.assertIs(receipt["external_authority"], False)

    def test_dedicated_recovery_bundle_and_strict_policy(self):
        self.security_files()
        value=self.write(require_security_reports=True,recovery_smoke=True)
        self.assertEqual(value["format"],"nexus-windows-preview-bundle-v3")
        self.assertEqual(value["packaged_smoke_steps"],["self-test","gui-self-test",
            "fixture-process-self-test","recovery-self-test","genesis-self-test"])
        self.assertEqual(value,verify_bundle(self.path,require_security_reports=True,
            require_recovery_smoke=True,strict_directory=True,
            expected_manifest_sha256=value["manifest_sha256"]))
        for flag in ("signed","publisher_authenticated","production_ready",
                     "release_eligible","external_authority","actual_revenue_verified"):
            self.assertIs(value[flag],False)
        for bad in (1,"true",None):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                verify_bundle(self.path,require_recovery_smoke=bad)
        payload={k:v for k,v in value.items() if k!="manifest_sha256"}
        payload["packaged_smoke_steps"].remove("recovery-self-test")
        altered=dict(payload,manifest_sha256=sha256(_json(payload).encode("ascii")).hexdigest())
        (self.path/MANIFEST).write_bytes(_canonical(altered))
        with self.assertRaisesRegex(ValueError,"manifest mismatch"):
            verify_bundle(self.path,require_recovery_smoke=True)

    def test_legacy_formats_do_not_meet_dedicated_recovery_policy(self):
        for secure in (False,True):
            if secure:
                self.security_files()
            value=self.write(require_security_reports=secure)
            self.assertEqual(value,verify_bundle(self.path,require_security_reports=secure))
            with self.assertRaisesRegex(ValueError,"dedicated recovery"):
                verify_bundle(self.path,require_recovery_smoke=True)
            for name in (CHECKSUM,GENESIS,MANIFEST):
                (self.path/name).unlink()

    def test_recovery_writer_requires_security_and_explicit_boolean(self):
        for flag in (True,1,"true"):
            with self.subTest(flag=flag),self.assertRaises(ValueError):
                self.write(recovery_smoke=flag)
            self.assertFalse((self.path/MANIFEST).exists())
            self.assertFalse((self.path/GENESIS).exists())
            self.assertFalse((self.path/CHECKSUM).exists())

    def test_verify_cli_accepts_independent_manifest_pin(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        from nexus_exchange.preview_bundle import main
        value=self.write()
        args=["preview_bundle","verify",str(self.path),"--strict-directory",
              "--manifest-sha256",value["manifest_sha256"]]
        with patch("sys.argv",args),redirect_stdout(StringIO()) as output:
            main()
        self.assertEqual(json.loads(output.getvalue()),value)
        with patch("sys.argv",args[:-1]+["0"*64]),self.assertRaisesRegex(ValueError,"manifest pin mismatch"):
            main()

    def test_security_report_resealed_tamper_and_missing_file_denied(self):
        from nexus_exchange.preview_security import SOURCE_REPORT
        from test_preview_security import seal
        _,source=self.security_files()
        self.write(require_security_reports=True)
        source["files"][0]["sha256"]="b"*64
        (self.path/SOURCE_REPORT).write_bytes(seal(source))
        with self.assertRaises(ValueError):
            verify_bundle(self.path)
        (self.path/SOURCE_REPORT).unlink()
        with self.assertRaises(ValueError):
            verify_bundle(self.path)

    def test_security_required_writer_rejects_missing_pair_before_writes(self):
        from nexus_exchange.preview_security import SOURCE_REPORT
        with self.assertRaises(ValueError):
            self.write(require_security_reports=True)
        self.security_files()
        (self.path/SOURCE_REPORT).unlink()
        with self.assertRaises(ValueError):
            self.write()
        self.assertFalse((self.path/MANIFEST).exists())
        self.assertFalse((self.path/GENESIS).exists())

    def test_legacy_verification_explicitly_cannot_meet_security_policy(self):
        old=self.write()
        self.assertEqual(old,verify_bundle(self.path))
        self.security_files()
        self.assertEqual(old,verify_bundle(self.path))
        with self.assertRaises(ValueError):
            verify_bundle(self.path,require_security_reports=True)


if __name__=="__main__":
    unittest.main()
