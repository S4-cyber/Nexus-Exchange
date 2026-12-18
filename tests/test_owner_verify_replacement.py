"""Release checks reject Git replacement refs without modifying the checkout."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from tools.owner_verify import verify


@unittest.skipUnless(shutil.which('git'), 'Git executable unavailable')
class ReplacementTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / 'nexus_exchange').mkdir()
        (self.root / 'nexus_exchange' / '__init__.py').write_text('', encoding='utf-8')
        (self.root / 'nexus_exchange' / 'release_security.py').write_text('pass\n', encoding='utf-8')
        (self.root / 'desktop.py').write_text('pass\n', encoding='utf-8')
        (self.root / 'tests').mkdir()
        (self.root / 'tests' / 'test_fixture.py').write_text(
            'import unittest\nclass T(unittest.TestCase):\n'
            '    def test_fixture(self): self.assertTrue(True)\n', encoding='utf-8')
        self.git('init', '-q')
        self.git('config', 'core.autocrlf', 'false')
        self.git('add', '.')
        self.commit('reviewed fixture')
        self.pin = self.git('rev-parse', 'HEAD').strip()

    def git(self, *args):
        return subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=' +
            str(self.root / '.git' / 'disabled-hooks'), *args], cwd=self.root, check=True,
            capture_output=True, text=True, timeout=20).stdout

    def commit(self, message):
        self.git('-c', 'user.name=Owned Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '-qm', message)

    def test_clean_control(self):
        self.assertEqual(verify(self.root, self.pin, platform='linux')['status'], 'passed')

    def test_replaced_commit_cannot_certify_other_tree(self):
        (self.root / 'desktop.py').write_text('# alternate fixture\npass\n', encoding='utf-8')
        self.git('add', '.')
        self.commit('alternate tree')
        alternate = self.git('rev-parse', 'HEAD').strip()
        self.git('replace', self.pin, alternate)
        self.git('reset', '--hard', self.pin)
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual(self.git('rev-parse', 'HEAD').strip(), self.pin)
        report = verify(self.root, self.pin, platform='linux')
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(report['checks'], [])
        self.assertEqual(self.git('replace').strip(), self.pin)

    def test_even_equivalent_tree_replacement_is_rejected(self):
        self.git('-c', 'user.name=Owned Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '--allow-empty', '-qm', 'same tree')
        alternate = self.git('rev-parse', 'HEAD').strip()
        self.git('replace', self.pin, alternate)
        self.git('reset', '--hard', self.pin)
        self.assertEqual(self.git('status', '--porcelain'), '')
        report = verify(self.root, self.pin, platform='linux')
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(report['checks'], [])
