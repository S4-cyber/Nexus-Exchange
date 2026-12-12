"""The callback watchdog needs only its reviewed socket shutdown constant."""
from pathlib import Path
import unittest

from nexus_exchange.release_security import scan_source


class ConsentSourcePinTests(unittest.TestCase):
    path = 'nexus_exchange/consent_callback.py'

    def setUp(self):
        self.raw = (Path(__file__).resolve().parents[1] / self.path).read_bytes()
        self.raw = self.raw.replace(b'\r\n', b'\n')

    def codes(self, raw, path=None):
        return {item['code'] for item in scan_source(path or self.path, raw)['findings']}

    def test_exact_callback_and_windows_line_endings(self):
        for raw in (self.raw, self.raw.replace(b'\n', b'\r\n')):
            with self.subTest(line_endings=b'\r\n' in raw):
                result = scan_source(self.path, raw)
                self.assertEqual(result['findings'], [])
                self.assertEqual(result['network_imports'], ['http.server', 'socket'])

    def test_changed_callback_requires_review_even_without_network_imports(self):
        for raw in (self.raw + b'\n# changed\n', b'pass\n'):
            with self.subTest(changed_size=len(raw)):
                self.assertIn('CONSENT_CALLBACK_REVIEW_REQUIRED', self.codes(raw))

    def test_socket_exception_does_not_extend_to_other_sources_or_imports(self):
        code = 'NETWORK_IMPORT_OUTSIDE_REVIEWED_SURFACE'
        self.assertIn(code, self.codes(self.raw, 'nexus_exchange/example.py'))
        for raw in (b'import socket\n', b'from socket import SHUT_RDWR\n',
                    b'from http.server import HTTPServer\n',
                    self.raw + b'\nimport socket\n'):
            with self.subTest(changed_size=len(raw)):
                self.assertIn(code, self.codes(raw))
