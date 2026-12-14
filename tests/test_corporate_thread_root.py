import hashlib
import json
import unittest

from nexus_exchange.corporate_thread_events import validate_thread_root

STAMP = '2026-12-02T00:00:00.000000+00:00'
DRAFT, RECIPIENT = 'a'*64, 'b'*64
ROOT = hashlib.sha256(json.dumps(dict(format='nexus-correspondence-thread-v1',
    draft_id=DRAFT, recipient_id=RECIPIENT, created_at=STAMP), sort_keys=True,
    separators=(',', ':'), ensure_ascii=True).encode('ascii')).hexdigest()


class ThreadRootTests(unittest.TestCase):
    def test_canonical_root(self):
        validate_thread_root(ROOT, DRAFT, RECIPIENT, STAMP)

    def test_reject_scope_substitution(self):
        for args in (('c'*64, DRAFT, RECIPIENT, STAMP),
                     (ROOT, 'c'*64, RECIPIENT, STAMP),
                     (ROOT, DRAFT, 'c'*64, STAMP),
                     (ROOT, DRAFT, RECIPIENT, '2026-12-01T00:00:00.000000+00:00')):
            with self.subTest(args=args), self.assertRaises(ValueError):
                validate_thread_root(*args)

    def test_malformed_and_extreme_timestamps_fail_closed(self):
        for stamp in ('0001-01-01T00:00:00.000000+01:00',
                      '9999-12-31T23:59:59.999999-01:00',
                      '2026-02-30T00:00:00.000000+00:00',
                      '2026-12-02T00:00:00.000000-00:00'):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                validate_thread_root(ROOT, DRAFT, RECIPIENT, stamp)
