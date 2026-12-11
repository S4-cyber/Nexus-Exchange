import unittest
from pathlib import Path

from nexus_exchange.release_security import scan_source

PATH = 'nexus_exchange/ollama_loopback.py'
ROOT = Path(__file__).resolve().parents[1]


class LoopbackTripwireTests(unittest.TestCase):
    def codes(self, path, raw):
        return {row['code'] for row in scan_source(path, raw)['findings']}

    def test_only_exact_candidate_at_exact_path(self):
        raw = (ROOT / PATH).read_bytes()
        report = scan_source(PATH, raw)
        self.assertEqual(report['findings'], [])
        self.assertEqual(report['network_imports'], ['socket'])
        self.assertEqual(self.codes(PATH, raw.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')), set())
        self.assertIn('NETWORK_IMPORT_OUTSIDE_REVIEWED_SURFACE', self.codes('nexus_exchange/other.py', raw))
        for changed in (raw+b'\n# drift\n', raw.replace(b'11434', b'11435'), b'pass\n'):
            self.assertIn('LOOPBACK_CONNECTOR_REVIEW_REQUIRED', self.codes(PATH, changed))
        self.assertIn('NETWORK_IMPORT_OUTSIDE_REVIEWED_SURFACE', self.codes(PATH, b'import socket\n'))

    def test_existing_restrictions_remain(self):
        self.assertIn('NETWORK_IMPORT_OUTSIDE_REVIEWED_SURFACE', self.codes('nexus_exchange/other.py', b'import socket\n'))
        self.assertIn('INSECURE_TRANSPORT_CALL', self.codes('nexus_exchange/other.py', b'import http.client\nhttp.client.HTTPConnection("127.0.0.1")\n'))
        self.assertIn('RESTRICTED_DYNAMIC_OR_PROCESS_CALL', self.codes('nexus_exchange/other.py', b'import subprocess\nsubprocess.run(["x"])\n'))


if __name__ == '__main__':
    unittest.main()
