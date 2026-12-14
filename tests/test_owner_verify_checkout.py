"""Owner release checks must reject hidden worktree state before executing code."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.owner_verify import verify
from test_owner_verify import ROOT, PIN, fake_runner


class EnvironmentTests(unittest.TestCase):
    def test_git_environment_is_not_inherited(self):
        run, stages, _ = fake_runner()
        with patch.dict(os.environ, {'GIT_INDEX_FILE': 'private-index',
                                     'GIT_WORK_TREE': 'other-checkout',
                                     'GIT_CONFIG_COUNT': '1',
                                     'PYTHONPATH': 'private-path'}):
            report = verify(ROOT, PIN, platform='linux', run=run)
        self.assertEqual(report['status'], 'passed')
        for call in run.call_args_list:
            env = call.kwargs.get('env')
            self.assertIsNotNone(env)
            self.assertFalse(any(k.upper().startswith('GIT_') for k in env))
            self.assertNotIn('PYTHONPATH', env)
        self.assertEqual(len(stages), 5)


@unittest.skipUnless(shutil.which('git'), 'Git executable unavailable')
class HiddenCheckoutTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / 'nexus_exchange').mkdir()
        (self.root / 'nexus_exchange' / '__init__.py').write_text('', encoding='utf-8')
        (self.root / 'nexus_exchange' / 'release_security.py').write_text('pass\n', encoding='utf-8')
        (self.root / 'desktop.py').write_text('pass\n', encoding='utf-8')
        (self.root / '.gitignore').write_text('hidden.py\n', encoding='utf-8')
        (self.root / 'tests').mkdir()
        (self.root / 'tests' / 'test_fixture.py').write_text(
            'import unittest\nclass T(unittest.TestCase):\n'
            '    def test_fixture(self): self.assertTrue(True)\n', encoding='utf-8')
        self.git('init', '-q')
        self.git('add', '.')
        self.git('-c', 'user.name=Owned Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '-qm', 'synthetic fixture')
        self.pin = self.git('rev-parse', 'HEAD').strip()

    def git(self, *args):
        return subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=' +
            str(self.root / '.git' / 'disabled-hooks'), *args], cwd=self.root, check=True,
            capture_output=True, text=True, timeout=20).stdout

    def assert_blocked(self):
        report = verify(self.root, self.pin, platform='linux')
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(report['checks'], [])
        self.assertEqual(report['reason'], 'CHECKOUT_NOT_CLEAN_OR_NOT_PINNED')
        self.assertNotIn(str(self.root), repr(report))

    def test_ignored_file_cannot_be_part_of_verified_checkout(self):
        (self.root / 'hidden.py').write_text('# local fixture\n', encoding='utf-8')
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_blocked()

    def test_assume_unchanged_file_is_not_verified(self):
        self.git('update-index', '--assume-unchanged', 'desktop.py')
        (self.root / 'desktop.py').write_text('# changed fixture\npass\n', encoding='utf-8')
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_blocked()

    def test_skip_worktree_file_is_not_verified(self):
        self.git('update-index', '--skip-worktree', 'desktop.py')
        (self.root / 'desktop.py').write_text('# changed fixture\npass\n', encoding='utf-8')
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_blocked()
