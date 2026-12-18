"""Owned synthetic archives; no executable is launched or extracted."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import warnings
import zipfile

from tools.preview_zip_audit import audit_zip


def canonical(data):
    return json.dumps(data, ensure_ascii=True, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('ascii')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def report(data, field):
    return canonical(dict(data, **{field: digest(canonical(data))})) + b'\n'


def ref(raw):
    return dict(bytes=len(raw), sha256=digest(raw))


class PreviewZipAuditTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'fixture.zip'
        exe = b'MZowned fixture, not executable code'
        self.members = {'NexusExchange.exe': exe, 'SHA256.txt': (digest(exe) + '\n').encode('ascii')}
        for name in ('GENESIS.json', 'BUILD-INVENTORY.json', 'SOURCE-REVIEW.json'):
            self.members[name] = report({'fixture': name}, 'report_sha256')
        def diagnostic_ref(name):
            raw = self.members[name]
            return dict(report_sha256=json.loads(raw)['report_sha256'], **ref(raw))
        manifest = dict(format='nexus-windows-preview-bundle-v2', kind='UNSIGNED_PORTABLE_PREVIEW',
            platform='windows-x64', build=dict(checkout_commit='a'*40, checkout_tree='b'*40,
                run_id=1, run_attempt=1, event='pull_request'),
            packaged_smoke_steps=['self-test', 'gui-self-test', 'fixture-process-self-test', 'genesis-self-test'],
            executable=dict(name='NexusExchange.exe', **ref(exe)),
            source_diagnostic=dict(name='GENESIS.json', **diagnostic_ref('GENESIS.json')),
            security_reports={name: diagnostic_ref(name) for name in ('BUILD-INVENTORY.json', 'SOURCE-REVIEW.json')},
            **dict.fromkeys(('signed', 'publisher_authenticated', 'production_ready',
                            'release_eligible', 'external_authority', 'actual_revenue_verified'), False))
        self.members['PREVIEW.json'] = report(manifest, 'manifest_sha256')
        self.manifest_pin = json.loads(self.members['PREVIEW.json'])['manifest_sha256']

    def write_zip(self, *, extra=None):
        with zipfile.ZipFile(self.path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, raw in self.members.items():
                archive.writestr(name, raw)
            if extra:
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore', UserWarning)
                    archive.writestr(*extra)
        return digest(self.path.read_bytes())

    def audit(self, pin):
        return audit_zip(self.path, zip_sha256=pin, manifest_sha256=self.manifest_pin)

    def test_exact_fixture_bytes_pass_without_extraction_or_authority(self):
        receipt = self.audit(self.write_zip())
        self.assertEqual(receipt['verified_members'], 6)
        self.assertEqual(receipt['executable_sha256'], digest(self.members['NexusExchange.exe']))
        self.assertIs(receipt['release_accepted'], False)
        self.assertIs(receipt['external_authority'], False)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_wrong_archive_pin_denies(self):
        self.write_zip()
        with self.assertRaisesRegex(ValueError, 'archive digest mismatch'):
            self.audit('0'*64)

    def test_only_v3_can_satisfy_required_recovery_declaration(self):
        pin = self.write_zip()
        self.assertIs(self.audit(pin)['recovery_smoke_declared'], False)
        with self.assertRaisesRegex(ValueError, 'dedicated recovery'):
            audit_zip(self.path, zip_sha256=pin, manifest_sha256=self.manifest_pin,
                      require_recovery_smoke=True)
        manifest = json.loads(self.members['PREVIEW.json'])
        del manifest['manifest_sha256']
        manifest['format'] = 'nexus-windows-preview-bundle-v3'
        manifest['packaged_smoke_steps'].insert(-1, 'recovery-self-test')
        self.members['PREVIEW.json'] = report(manifest, 'manifest_sha256')
        self.manifest_pin = json.loads(self.members['PREVIEW.json'])['manifest_sha256']
        pin = self.write_zip()
        result = audit_zip(self.path, zip_sha256=pin, manifest_sha256=self.manifest_pin,
                           require_recovery_smoke=True)
        self.assertIs(result['recovery_smoke_declared'], True)
        self.assertIs(result['exact_checkout_pins_checked'], False)
        for bad in (1, None, 'true'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                audit_zip(self.path, zip_sha256=pin, manifest_sha256=self.manifest_pin,
                          require_recovery_smoke=bad)

    def test_wrong_version_or_resealed_smoke_sequence_denies_without_checkout_pins(self):
        original = json.loads(self.members['PREVIEW.json'])
        del original['manifest_sha256']
        old = original['packaged_smoke_steps']
        new = old[:-1] + ['recovery-self-test', old[-1]]
        for version, steps in ((2, new), (3, old), (3, None), (3, new[::-1]),
                               (3, new + ['recovery-self-test']), (4, new)):
            with self.subTest(version=version, steps=steps):
                manifest = dict(original, format=f'nexus-windows-preview-bundle-v{version}',
                                packaged_smoke_steps=steps)
                self.members['PREVIEW.json'] = report(manifest, 'manifest_sha256')
                self.manifest_pin = json.loads(self.members['PREVIEW.json'])['manifest_sha256']
                with self.assertRaises(ValueError):
                    self.audit(self.write_zip())

    def test_wrong_manifest_pin_denies(self):
        pin = self.write_zip()
        with self.assertRaises(ValueError):
            audit_zip(self.path, zip_sha256=pin, manifest_sha256='0'*64)

    def test_executable_replacement_denies_even_with_updated_archive_pin(self):
        self.members['NexusExchange.exe'] += b'changed'
        with self.assertRaisesRegex(ValueError, 'executable digest mismatch'):
            self.audit(self.write_zip())

    def test_security_report_replacement_denies_even_with_updated_archive_pin(self):
        self.members['SOURCE-REVIEW.json'] = report({'fixture': 'changed'}, 'report_sha256')
        with self.assertRaisesRegex(ValueError, 'security report digest mismatch'):
            self.audit(self.write_zip())

    def test_traversal_and_duplicate_members_deny(self):
        for name in ('../unexpected', 'PREVIEW.json'):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, 'unexpected archive layout'):
                    self.audit(self.write_zip(extra=(name, b'fixture')))

    def test_missing_member_denies(self):
        del self.members['GENESIS.json']
        with self.assertRaisesRegex(ValueError, 'unexpected archive layout'):
            self.audit(self.write_zip())

    def test_oversized_metadata_denies(self):
        self.members['SHA256.txt'] = b'x'*66
        with self.assertRaisesRegex(ValueError, 'unsupported archive member'):
            self.audit(self.write_zip())

    def test_redirected_archive_denies(self):
        pin = self.write_zip()
        target = self.path.with_name('redirect.zip')
        try:
            target.symlink_to(self.path)
        except (OSError, NotImplementedError):
            self.skipTest('symlink creation unavailable')
        with self.assertRaises(ValueError):
            audit_zip(target, zip_sha256=pin, manifest_sha256=self.manifest_pin)

    def test_opened_identity_mismatch_denies_before_archive_processing(self):
        from unittest.mock import patch
        pin = self.write_zip()
        with patch('tools.preview_zip_audit._opened_snapshot', return_value=((0, 0, 0), ())):
            with self.assertRaisesRegex(ValueError, 'archive changed before audit'):
                self.audit(pin)

    def test_opened_snapshot_drift_denies_after_member_validation(self):
        from unittest.mock import patch
        from tools.preview_zip_audit import _opened_snapshot
        pin = self.write_zip()
        with patch('tools.preview_zip_audit._opened_snapshot', side_effect=lambda fd: drift(fd)):
            calls = []
            def drift(fd):
                binding, snapshot = _opened_snapshot(fd)
                calls.append(None)
                return binding, (snapshot, len(calls))
            with self.assertRaisesRegex(ValueError, 'archive changed during audit'):
                self.audit(pin)

    def test_windows_binding_uses_native_identity_not_crt_file_ids(self):
        from types import SimpleNamespace
        from tools.preview_zip_audit import _windows_binding
        basic = SimpleNamespace(attributes=0, volume=4, index_high=0, index_low=8,
                                size_high=0, size_low=19)
        extended = SimpleNamespace(volume=5, file_id=(8).to_bytes(16, 'little'))
        self.assertEqual(_windows_binding(basic, extended, wide=True), (5, 8, 19))
        self.assertEqual(_windows_binding(basic, extended, wide=False), (4, 8, 19))
        basic.attributes = 0x400
        with self.assertRaises(ValueError):
            _windows_binding(basic, extended, wide=True)
        basic.attributes = 0
        extended.file_id = (2**80+8).to_bytes(16, 'little')
        with self.assertRaises(ValueError):
            _windows_binding(basic, extended, wide=False)
        extended.file_id = bytes(16)
        with self.assertRaises(ValueError):
            _windows_binding(basic, extended, wide=True)

    def test_parser_uses_the_exact_captured_archive_not_the_live_file(self):
        from io import BytesIO
        from unittest.mock import patch
        pin = self.write_zip()
        expected = self.path.read_bytes()
        original = zipfile.ZipFile
        streams = []

        def inspect(stream, *args, **kwargs):
            self.assertIsInstance(stream, BytesIO)
            self.assertEqual(stream.getvalue(), expected)
            self.assertEqual(digest(stream.getvalue()), pin)
            streams.append(stream)
            return original(stream, *args, **kwargs)

        with patch('tools.preview_zip_audit.zipfile.ZipFile', side_effect=inspect):
            receipt = self.audit(pin)
        self.assertEqual(receipt['verified_members'], 6)
        self.assertEqual(len(streams), 1)
        self.assertTrue(streams[0].closed)

    def test_unpinned_archive_never_reaches_parser(self):
        from unittest.mock import patch
        self.write_zip()
        with patch('tools.preview_zip_audit.zipfile.ZipFile') as parser:
            with self.assertRaisesRegex(ValueError, 'archive digest mismatch'):
                self.audit('0'*64)
            parser.assert_not_called()

    def test_invalid_build_identity_denied_with_matching_archive_and_manifest_pins(self):
        original = json.loads(self.members['PREVIEW.json'])
        del original['manifest_sha256']
        build = original['build']
        for bad in (None, dict(build, run_id=True), dict(build, run_attempt=0),
                    dict(build, checkout_tree='invalid'), dict(build, checkout_commit='A'*40),
                    dict(build, event='schedule'), dict(build, extra=1)):
            with self.subTest(build=bad):
                self.members['PREVIEW.json'] = report(dict(original, build=bad), 'manifest_sha256')
                self.manifest_pin = json.loads(self.members['PREVIEW.json'])['manifest_sha256']
                with self.assertRaises(ValueError):
                    self.audit(self.write_zip())

    def test_exact_build_pins_and_legacy_receipt(self):
        pin = self.write_zip()
        self.assertIs(self.audit(pin)['build_pins_checked'], False)
        receipt = audit_zip(self.path, zip_sha256=pin, manifest_sha256=self.manifest_pin,
                            expected_tree='b'*40, expected_run_id=1, expected_run_attempt=1)
        self.assertIs(receipt['build_pins_checked'], True)
        self.assertIs(receipt['release_accepted'], False)
        self.assertIs(receipt['external_authority'], False)

    def test_mismatched_or_partial_build_pins_deny(self):
        pin = self.write_zip()
        for pins in (dict(expected_tree='c'*40, expected_run_id=1, expected_run_attempt=1),
                     dict(expected_tree='b'*40, expected_run_id=2, expected_run_attempt=1),
                     dict(expected_tree='b'*40, expected_run_id=1, expected_run_attempt=2),
                     dict(expected_tree='b'*40),
                     dict(expected_tree='b'*40, expected_run_id=True, expected_run_attempt=1)):
            with self.subTest(pins=pins):
                with self.assertRaises(ValueError):
                    audit_zip(self.path, zip_sha256=pin, manifest_sha256=self.manifest_pin, **pins)

    def test_all_five_checkout_pins_and_smoke_declarations(self):
        pin = self.write_zip()
        self.assertIs(self.audit(pin)['exact_checkout_pins_checked'], False)
        receipt = audit_zip(self.path, zip_sha256=pin, manifest_sha256=self.manifest_pin,
                            expected_tree='b'*40, expected_run_id=1, expected_run_attempt=1,
                            expected_checkout_commit='a'*40, expected_event='pull_request')
        self.assertIs(receipt['exact_checkout_pins_checked'], True)
        self.assertIs(receipt['build_pins_checked'], True)
        self.assertIs(receipt['release_accepted'], False)
        self.assertIs(receipt['external_authority'], False)

    def test_exact_checkout_pin_mismatch_or_incomplete_scope_denies(self):
        pin = self.write_zip()
        base = dict(expected_tree='b'*40, expected_run_id=1, expected_run_attempt=1)
        for pins in (dict(base, expected_checkout_commit='c'*40, expected_event='pull_request'),
                     dict(base, expected_checkout_commit='a'*40, expected_event='push'),
                     dict(base, expected_checkout_commit='a'*40),
                     dict(base, expected_event='pull_request'),
                     dict(expected_checkout_commit='a'*40, expected_event='pull_request'),
                     dict(base, expected_checkout_commit='A'*40, expected_event='pull_request'),
                     dict(base, expected_checkout_commit='a'*40, expected_event='schedule')):
            with self.subTest(pins=pins), self.assertRaises(ValueError):
                audit_zip(self.path, zip_sha256=pin, manifest_sha256=self.manifest_pin, **pins)

    def test_exact_checkout_rejects_missing_or_altered_smoke_declarations(self):
        original = json.loads(self.members['PREVIEW.json'])
        del original['manifest_sha256']
        steps = original['packaged_smoke_steps']
        for changed in (None, [], steps[::-1], steps+['extra']):
            with self.subTest(steps=changed):
                manifest = dict(original, packaged_smoke_steps=changed)
                self.members['PREVIEW.json'] = report(manifest, 'manifest_sha256')
                self.manifest_pin = json.loads(self.members['PREVIEW.json'])['manifest_sha256']
                pin = self.write_zip()
                with self.assertRaisesRegex(ValueError, 'packaged smoke declarations'):
                    audit_zip(self.path, zip_sha256=pin, manifest_sha256=self.manifest_pin,
                              expected_tree='b'*40, expected_run_id=1, expected_run_attempt=1,
                              expected_checkout_commit='a'*40, expected_event='pull_request')
