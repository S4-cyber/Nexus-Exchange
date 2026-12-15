"""Owner preview runner: synthetic process and bundle-verifier boundaries."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from tools.owner_preview_verify import run_preview_checks, inspect_pass_receipt

PINS = dict(commit='a' * 40, tree='b' * 40, run_id=123, attempt=1,
            event='pull_request', manifest_sha256='c' * 64)
BUILD = dict(checkout_commit=PINS['commit'], checkout_tree=PINS['tree'],
             run_id=123, run_attempt=1, event='pull_request')
STEPS = ['self-test', 'gui-self-test', 'fixture-process-self-test',
         'recovery-self-test', 'genesis-self-test']


class OwnerPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name).resolve()
        self.bundle = dict(build=BUILD, manifest_sha256=PINS['manifest_sha256'],
                           source_diagnostic={'report_sha256': 'd' * 64})
        self.verify = Mock(return_value=self.bundle)
        self.run = Mock(return_value=subprocess.CompletedProcess([], 0))
        patcher = patch('tools.owner_preview_verify.verify_bundle', self.verify)
        patcher.start()
        self.addCleanup(patcher.stop)

    def check(self, **changes):
        options = dict(PINS, confirmed=True, platform='win32', run=self.run)
        options.update(changes)
        return run_preview_checks(self.path, **options)

    def test_fixed_sequence_and_pins(self):
        with patch.dict('os.environ', {'NEXUS_TEST_SECRET': 'synthetic-secret'}):
            result = self.check()
        self.assertEqual(result['status'], 'passed')
        self.assertEqual([x['name'] for x in result['checks']], STEPS)
        self.assertEqual(self.verify.call_count, 6)
        for call in self.verify.call_args_list:
            self.assertEqual(call.kwargs, dict(expected_commit=PINS['commit'],
                expected_tree=PINS['tree'], expected_run=123, expected_attempt=1,
                expected_event='pull_request', expected_manifest_sha256=PINS['manifest_sha256'],
                require_security_reports=True, require_recovery_smoke=True, strict_directory=True))
        for i, call in enumerate(self.run.call_args_list):
            expected = [str(self.path / 'NexusExchange.exe'), '--' + STEPS[i]]
            if i == 4:
                expected.append('--genesis-expected-sha256=' + 'd' * 64)
            self.assertEqual(call.args[0], expected)
            self.assertIs(call.kwargs['shell'], False)
            self.assertEqual(call.kwargs['cwd'], self.path)
            self.assertGreater(call.kwargs['timeout'], 0)
            self.assertNotIn('NEXUS_TEST_SECRET', call.kwargs['env'])
        self.assertTrue(result['frozen_smoke_checks_passed'])
        self.assertTrue(inspect_pass_receipt('NEXUS_OWNER_PREVIEW ' + json.dumps(result),
                                            **PINS)['receipt_matches'])
        for flag in ('publisher_authenticated', 'release_accepted', 'external_authority'):
            self.assertIs(result[flag], False)
        self.assertNotIn(str(self.path), repr(result))

    def test_no_execution_without_explicit_confirmation_or_windows(self):
        for changes in ({'confirmed': None}, {'confirmed': 1}, {'platform': 'linux'}):
            with self.subTest(changes=changes):
                self.assertEqual(self.check(**changes)['status'], 'blocked')
        self.verify.assert_not_called()
        self.run.assert_not_called()

    def test_missing_or_invalid_pins_never_read_or_run(self):
        for changes in ({'commit': None}, {'tree': 'B' * 40}, {'run_id': True},
                        {'attempt': 0}, {'event': 'unknown'}, {'manifest_sha256': None}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.check(**changes)
        self.verify.assert_not_called()
        self.run.assert_not_called()

    def test_wrong_bundle_and_invalid_diagnostic_block_before_execution(self):
        self.verify.side_effect = ValueError('private path')
        receipt = self.check()
        self.assertEqual(receipt['status'], 'blocked')
        self.assertNotIn('private path', repr(receipt))
        self.run.assert_not_called()
        self.verify.side_effect = None
        self.verify.return_value = dict(self.bundle, source_diagnostic={'report_sha256': 'invalid'})
        self.assertEqual(self.check()['status'], 'blocked')
        self.run.assert_not_called()

    def test_changed_bundle_after_success_stops_next_stage(self):
        self.verify.side_effect = [self.bundle, ValueError('changed')]
        receipt = self.check()
        self.assertEqual(receipt['status'], 'blocked')
        self.assertEqual(receipt['reason'], 'BUNDLE_CHANGED_DURING_VERIFICATION')
        self.assertEqual(self.run.call_count, 1)
        self.assertFalse(receipt['frozen_smoke_checks_passed'])

    def test_failure_timeout_and_unavailable_stop(self):
        for failure, status in ((subprocess.CompletedProcess([], 2), 'failed'),
                                (subprocess.TimeoutExpired('private', 180), 'timed_out'),
                                (OSError('private'), 'unable_to_run')):
            with self.subTest(status=status):
                self.run.reset_mock()
                self.run.side_effect = [subprocess.CompletedProcess([], 0), failure]
                receipt = self.check()
                self.assertEqual(receipt['status'], 'failed')
                self.assertEqual(receipt['checks'][-1]['status'], status)
                self.assertEqual(self.run.call_count, 2)
                self.assertFalse(receipt['frozen_smoke_checks_passed'])
                self.assertNotIn('private', repr(receipt))

    def test_final_drift_blocks_passing_receipt(self):
        self.verify.side_effect = [self.bundle] * 5 + [dict(self.bundle, extra=True)]
        receipt = self.check()
        self.assertEqual(self.run.call_count, 5)
        self.assertEqual(receipt['status'], 'blocked')
        self.assertFalse(receipt['frozen_smoke_checks_passed'])


class RealBundleFixtureTests(unittest.TestCase):
    def test_v3_bundle_verification_and_strict_layout_before_launch(self):
        from test_preview_bundle import report
        from test_preview_security import reports, seal
        from nexus_exchange.preview_bundle import write_bundle, EXE
        from nexus_exchange.preview_security import BUILD_REPORT, SOURCE_REPORT
        from nexus_exchange.release_security import PACKAGER

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve()
            (path / EXE).write_bytes(b'MZowned synthetic fixture; never execute')
            build, source = reports()
            build['distributions'] = [dict(name=k, version=v, license_expression_hint=None,
                license_metadata_hint=None) for k, v in sorted(PACKAGER.items())]
            (path / BUILD_REPORT).write_bytes(seal(build))
            (path / SOURCE_REPORT).write_bytes(seal(source))
            options = {k: v for k, v in PINS.items() if k != 'manifest_sha256'}
            manifest = write_bundle(path, diagnostic=report(), require_security_reports=True,
                                    recovery_smoke=True, **options)
            pins = dict(options, manifest_sha256=manifest['manifest_sha256'])
            run = Mock(return_value=subprocess.CompletedProcess([], 0))
            result = run_preview_checks(path, **pins, confirmed=True, platform='win32', run=run)
            self.assertEqual(result['status'], 'passed')
            self.assertEqual(run.call_count, 5)
            run.reset_mock()
            bad = dict(pins, manifest_sha256='0' * 64)
            self.assertEqual(run_preview_checks(path, **bad, confirmed=True,
                platform='win32', run=run)['status'], 'blocked')
            (path / 'unexpected-sidecar.txt').write_text('fixture', encoding='ascii')
            self.assertEqual(run_preview_checks(path, **pins, confirmed=True,
                platform='win32', run=run)['status'], 'blocked')
            run.assert_not_called()



def receipt_fixture():
    return dict(format='nexus-owner-preview-smoke-v1',
                build=dict(checkout_commit=PINS['commit'], checkout_tree=PINS['tree'],
                           run_id=123, run_attempt=1, event='pull_request'),
                manifest_sha256=PINS['manifest_sha256'], status='passed',
                checks=[dict(name=n, status='passed') for n in STEPS],
                frozen_smoke_checks_passed=True, publisher_authenticated=False,
                release_accepted=False, external_authority=False)


class ReceiptTests(unittest.TestCase):
    def check(self, data, **pins):
        return inspect_pass_receipt('NEXUS_OWNER_PREVIEW '+json.dumps(data),
                                    **(PINS | pins))

    def test_exact_claim_is_not_authority(self):
        self.assertEqual(self.check(receipt_fixture()), dict(receipt_matches=True,
            owner_authenticated=False, execution_verified=False,
            release_accepted=False, external_authority=False))

    def test_schema_flags_and_stage_order(self):
        for changed in [dict(status='failed'), dict(release_accepted=True),
                        dict(external_authority=0), dict(frozen_smoke_checks_passed=1),
                        dict(extra='fixture'), dict(checks=[])]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.check(receipt_fixture() | changed)
        value = receipt_fixture()
        value['checks'].reverse()
        with self.assertRaises(ValueError):
            self.check(value)

    def test_independent_pins_and_types(self):
        for changed in [dict(commit='d'*40), dict(run_id=True), dict(attempt=2),
                        dict(manifest_sha256='f'*64)]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.check(receipt_fixture(), **changed)
        value = receipt_fixture()
        value['build']['run_attempt'] = True
        with self.assertRaises(ValueError):
            self.check(value)

    def test_untrusted_json_is_bounded_and_unique(self):
        valid = 'NEXUS_OWNER_PREVIEW '+json.dumps(receipt_fixture())
        for raw in [valid+'\n'+valid, valid+' '*4096, valid.replace('"status": "passed"',
                    '"status": "failed", "status": "passed"', 1),
                    'NEXUS_OWNER_PREVIEW '+ '['*1500+']'*1500,
                    valid.replace('"run_attempt": 1', '"run_attempt": NaN'),
                    valid+'\x00', valid.replace('NEXUS_OWNER_PREVIEW ', '')]:
            with self.subTest(raw=raw[:60]), self.assertRaises(ValueError):
                inspect_pass_receipt(raw, **PINS)
