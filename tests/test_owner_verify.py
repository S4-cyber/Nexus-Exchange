"""Development-only verification harness: fake commands, no commercial runtime."""
import hashlib
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from tools.owner_verify import verify

PIN = 'a' * 40
ROOT = Path.cwd().resolve()


def fake_runner(*, status='', head=PIN, fail=None, timeout=None, drift=False):
    stages = []
    checks = []

    def run(args, **kwargs):
        assert kwargs['cwd'] == ROOT
        assert kwargs['shell'] is False
        assert kwargs['timeout'] > 0
        if args[0] == 'git':
            checks.append(tuple(args))
            if '--show-toplevel' in args:
                output = str(ROOT) + '\n'
            elif 'rev-parse' in args:
                output = ('b' * 40 if drift and stages else head) + '\n'
            elif 'ls-files' in args:
                raw = (ROOT / 'tools' / 'owner_verify.py').read_bytes()
                digest = hashlib.sha1(('blob %d\0' % len(raw)).encode('ascii') + raw,
                                      usedforsecurity=False).hexdigest()
                output = 'H 100644 ' + digest + ' 0\ttools/owner_verify.py\0'
            else:
                output = status
            return subprocess.CompletedProcess(args, 0, output, '')
        stages.append(tuple(args))
        if timeout is not None and len(stages) == timeout:
            raise subprocess.TimeoutExpired(args, kwargs['timeout'])
        return subprocess.CompletedProcess(args, 1 if fail == len(stages) else 0)
    return Mock(side_effect=run), stages, checks


class OwnerVerifyTests(unittest.TestCase):
    def test_windows_fixture_runs_fixed_ci_sequence(self):
        run, stages, checks = fake_runner()
        report = verify(ROOT, PIN, platform='win32', run=run)
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(report['commit'], PIN)
        self.assertEqual([s['name'] for s in report['checks']],
                         ['source', 'unit', 'desktop', 'gui', 'fixture-process', 'genesis', 'recovery'])
        self.assertTrue(all(x['status'] == 'passed' for x in report['checks']))
        self.assertEqual(len(stages), 7)
        self.assertTrue(all('-B' in args and '-s' in args and '-E' in args for args in stages))
        for call in run.call_args_list:
            if call.args[0][0] != 'git':
                self.assertEqual(call.kwargs['env']['PYTHONDONTWRITEBYTECODE'], '1')
                self.assertNotIn('PYTHONPATH', call.kwargs['env'])
        self.assertGreater(len(checks), 6)
        self.assertIs(report['release_accepted'], False)
        self.assertIs(report['external_authority'], False)

    def test_linux_explicit_gui_skip_not_native_verification(self):
        run, stages, _ = fake_runner()
        report = verify(ROOT, PIN, platform='linux', run=run)
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(len(stages), 6)
        self.assertIn({'name': 'gui', 'status': 'not_run_non_windows'}, report['checks'])
        self.assertFalse(report['windows_native_checks_run'])

    def test_recovery_is_required_even_without_gui(self):
        for platform, count in (('win32', 7), ('linux', 6)):
            for failure, status in (({'fail': count}, 'failed'), ({'timeout': count}, 'timed_out')):
                with self.subTest(platform=platform, status=status):
                    run, stages, _ = fake_runner(**failure)
                    report = verify(ROOT, PIN, platform=platform, run=run)
                    self.assertEqual(report['status'], 'failed')
                    self.assertEqual(stages[-1][-2:], ('desktop.py', '--recovery-self-test'))
                    self.assertEqual(report['checks'][-1]['name'], 'recovery')
                    self.assertEqual(report['checks'][-1]['status'], status)
                    self.assertFalse(report['windows_native_checks_run'])
                    self.assertFalse(report['release_accepted'])

    def test_checkout_drift_after_recovery_blocks_final_receipt(self):
        run, stages, _ = fake_runner()

        def drift_after_recovery(args, **kwargs):
            if args[0] == 'git' and 'rev-parse' in args and '--verify' in args:
                if stages and stages[-1][-1] == '--recovery-self-test':
                    return subprocess.CompletedProcess(args, 0, 'b' * 40 + '\n', '')
            return run(args, **kwargs)

        report = verify(ROOT, PIN, platform='win32', run=drift_after_recovery)
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(report['reason'], 'CHECKOUT_CHANGED_DURING_VERIFICATION')
        self.assertEqual(report['checks'][-1]['name'], 'recovery')
        self.assertFalse(report['windows_native_checks_run'])

    def test_dirty_or_wrong_pin_blocks_before_any_python_stage(self):
        for kwargs in ({'status': '?? private-file\n'}, {'head': 'b'*40}):
            run, stages, _ = fake_runner(**kwargs)
            report = verify(ROOT, PIN, platform='win32', run=run)
            self.assertEqual(report['status'], 'blocked')
            self.assertEqual(stages, [])
            self.assertNotIn('private-file', repr(report))

    def test_invalid_pin_never_runs_commands(self):
        run, stages, _ = fake_runner()
        with self.assertRaises(ValueError):
            verify(ROOT, 'HEAD', platform='win32', run=run)
        run.assert_not_called()
        self.assertEqual(stages, [])

    def test_failing_stage_stops_without_false_green(self):
        run, stages, _ = fake_runner(fail=2)
        report = verify(ROOT, PIN, platform='win32', run=run)
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(len(stages), 2)
        self.assertEqual(report['checks'][-1], {'name': 'unit', 'status': 'failed', 'exit_code': 1})
        self.assertFalse(report['windows_native_checks_run'])

    def test_timeout_stops_without_untrusted_output(self):
        run, stages, _ = fake_runner(timeout=1)
        report = verify(ROOT, PIN, platform='win32', run=run)
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['checks'], [{'name': 'source', 'status': 'timed_out'}])
        self.assertEqual(len(stages), 1)
        self.assertNotIn(str(ROOT), repr(report))

    def test_changed_head_blocks_remaining_stages(self):
        run, stages, _ = fake_runner(drift=True)
        report = verify(ROOT, PIN, platform='win32', run=run)
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(len(stages), 1)
        self.assertEqual(report['checks'][0]['name'], 'source')

    def test_git_failure_redacts_error(self):
        run = Mock(side_effect=OSError('secret path or data'))
        report = verify(ROOT, PIN, platform='win32', run=run)
        self.assertEqual(report['status'], 'blocked')
        self.assertNotIn('secret', repr(report))
        self.assertEqual(report['checks'], [])


@unittest.skipUnless(shutil.which('git'), 'Git executable unavailable')
class RealFixtureTests(unittest.TestCase):
    def test_real_clean_checkout_and_dirty_block(self):
        # Owned synthetic programs exercise real Git and subprocess plumbing,
        # not actual Nexus desktop, packaging, or cryptographic verification.
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / 'nexus_exchange').mkdir()
            (root / 'nexus_exchange' / '__init__.py').write_text('', encoding='utf-8')
            (root / 'nexus_exchange' / 'release_security.py').write_text(
                "import sys\nassert sys.argv[1:] == ['source', '.']\n", encoding='utf-8')
            (root / 'desktop.py').write_text(
                "import sys\nassert sys.argv[1] in ('--self-test', '--gui-self-test', "
                "'--fixture-process-self-test', '--genesis-self-test', '--recovery-self-test')\n", encoding='utf-8')
            (root / 'tests').mkdir()
            (root / 'tests' / 'test_fixture.py').write_text(
                "import unittest\nclass T(unittest.TestCase):\n"
                "    def test_owned_fixture(self): self.assertTrue(True)\n", encoding='utf-8')
            def git(*args):
                return subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=' +
                    str(root / '.git' / 'disabled-hooks'), *args], cwd=root, check=True,
                    capture_output=True, text=True, timeout=20).stdout.strip()
            git('init', '-q')
            git('config', 'core.autocrlf', 'false')
            git('add', '.')
            git('-c', 'user.name=Owned Fixture', '-c', 'user.email=fixture@example.invalid',
                'commit', '-qm', 'synthetic fixture')
            pin = git('rev-parse', 'HEAD')
            receipt = verify(root, pin)
            self.assertEqual(receipt['status'], 'passed')
            self.assertFalse(receipt['release_accepted'])
            self.assertIn({'name': 'recovery', 'status': 'passed', 'exit_code': 0}, receipt['checks'])
            (root / 'local-untracked.txt').write_text('fixture', encoding='utf-8')
            blocked = verify(root, pin)
            self.assertEqual(blocked['status'], 'blocked')
            self.assertEqual(blocked['checks'], [])
            self.assertNotIn('local-untracked.txt', repr(blocked))


if __name__ == '__main__':
    unittest.main()
