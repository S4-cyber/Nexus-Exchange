"""The owner source receipt is limited to ordinary tracked Git files."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from tools.owner_verify import verify


@unittest.skipUnless(shutil.which('git'), 'Git executable unavailable')
class IndexModeTests(unittest.TestCase):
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
        self.git('config', 'core.symlinks', 'false')
        self.git('add', '.')
        self.commit('ordinary fixture')

    def git(self, *args, root=None):
        return subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=' +
            str(self.root / '.git' / 'disabled-hooks'), *args], cwd=self.root if root is None else root,
            check=True, capture_output=True, text=True, timeout=20).stdout.strip()

    def commit(self, message, *, root=None):
        self.git('-c', 'user.name=Owned Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '-qm', message, root=root)

    def assert_blocked(self):
        self.assertEqual(self.git('status', '--porcelain', '--ignore-submodules=none'), '')
        report = verify(self.root, self.git('rev-parse', 'HEAD'), platform='linux')
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(report['checks'], [])
        self.assertEqual(report['reason'], 'CHECKOUT_NOT_CLEAN_OR_NOT_PINNED')
        self.assertNotIn(str(self.root), repr(report))

    def test_ordinary_files_including_executable_mode_are_allowed(self):
        self.git('update-index', '--chmod=+x', 'desktop.py')
        self.commit('ordinary executable mode')
        # Respect filesystems without executable permissions (including Windows).
        self.git('config', 'core.filemode', 'false')
        self.assertEqual(verify(self.root, self.git('rev-parse', 'HEAD'),
                                platform='linux')['status'], 'passed')

    def test_tracked_link_is_denied_even_without_os_symlink_support(self):
        link = self.root / 'fixture-link'
        link.write_bytes(b'desktop.py')
        blob = self.git('hash-object', '-w', 'fixture-link')
        self.git('update-index', '--add', '--cacheinfo', '120000,' + blob + ',fixture-link')
        self.commit('tracked symlink represented as text')
        self.assert_blocked()

    def test_clean_nested_gitlink_is_denied(self):
        nested = self.root / 'nested'
        nested.mkdir()
        self.git('init', '-q', root=nested)
        (nested / 'fixture.txt').write_text('synthetic fixture\n', encoding='utf-8')
        self.git('add', '.', root=nested)
        self.commit('nested fixture', root=nested)
        self.git('add', 'nested')
        self.commit('tracked gitlink')
        self.assert_blocked()
