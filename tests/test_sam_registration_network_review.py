"""Regression for the exact new transport surface, not a security clearance."""
from pathlib import Path
import unittest
from nexus_exchange.release_security import scan_source

PATH = 'nexus_exchange/sam_registration_fetch.py'


class RegistrationNetworkReviewTests(unittest.TestCase):
    def test_new_module_exact_source_passes_tripwire(self):
        raw = (Path(__file__).resolve().parents[1] / PATH).read_bytes()
        self.assertEqual(scan_source(PATH, raw)['findings'], [])

    def test_no_general_network_allowance_or_dynamic_origin(self):
        def codes(path, expression):
            raw = ('import http.client\nhttp.client.HTTPSConnection(' + expression + ')\n').encode()
            return {item['code'] for item in scan_source(path, raw)['findings']}
        self.assertEqual(codes(PATH, "'api.sam.gov', 443"), set())
        for expression in ('user_host, 443', "'other.example', 443", "'api.sam.gov', 444", "'api.sam.gov', port"):
            self.assertIn('HTTPS_ORIGIN_REVIEW_REQUIRED', codes(PATH, expression))
        self.assertIn('NETWORK_IMPORT_OUTSIDE_REVIEWED_SURFACE',
                      codes('nexus_exchange/unreviewed.py', "'api.sam.gov', 443"))
        self.assertIn('NETWORK_IMPORT_OUTSIDE_REVIEWED_SURFACE',
                      {item['code'] for item in scan_source(PATH, b'import socket\n')['findings']})


if __name__ == '__main__':
    unittest.main()
