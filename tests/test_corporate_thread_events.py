import copy
import hashlib
import json
import unittest

from nexus_exchange.corporate_thread_events import project_events

STAMP = '2026-12-02T00:00:00.000000+00:00'
THREAD = 'a'*64


def event(parent=THREAD, sequence=1, kind='SIMULATED_REPLY', stamp=STAMP, ref=None):
    raw = dict(thread_id=THREAD, parent_sha256=parent, sequence=sequence,
               kind=kind, evidence_reference=ref or 'sha256:'+'b'*64+';bytes:12',
               recorded_at=stamp)
    raw['event_sha256'] = hashlib.sha256(json.dumps(raw, sort_keys=True,
        separators=(',', ':'), ensure_ascii=True).encode('ascii')).hexdigest()
    return raw


class ThreadEventProjectionTests(unittest.TestCase):
    def test_empty_and_ordered_chain(self):
        self.assertEqual(project_events(THREAD, THREAD, STAMP, []), [])
        first = event()
        second = event(first['event_sha256'], 2, 'LOCAL_FOLLOWUP_DRAFT',
                       ref='sha256:'+'c'*64+';bytes:24')
        source = [first, second]
        result = project_events(THREAD, second['event_sha256'], STAMP, source)
        self.assertEqual(result, source)
        self.assertIsNot(result[0], first)
        result[0]['kind'] = 'other'
        self.assertEqual(first['kind'], 'SIMULATED_REPLY')

    def test_rejects_untrusted_fields_and_kinds(self):
        for row in (dict(event(), body='private'), event(kind='SENT'),
                    event(sequence=True), event(ref='file:///private'),
                    event(ref='sha256:'+'b'*64+';bytes:16777217')):
            with self.subTest(row=row), self.assertRaises(ValueError):
                project_events(THREAD, row['event_sha256'], STAMP, [row])

    def test_rejects_chain_and_clock_drift(self):
        first = event()
        for row in (event(parent='d'*64), event(sequence=2),
                    event(stamp='2026-12-01T00:00:00.000000+00:00'),
                    event(stamp='2026-12-02T00:00:00+00:00'),
                    dict(first, evidence_reference='sha256:'+'e'*64+';bytes:12')):
            with self.subTest(row=row), self.assertRaises(ValueError):
                project_events(THREAD, row['event_sha256'], STAMP, [row])
        with self.assertRaises(ValueError):
            project_events(THREAD, THREAD, STAMP, [first])
        with self.assertRaises(ValueError):
            project_events(THREAD, 'f'*64, STAMP, [])

    def test_bounds_and_duplicate_references(self):
        first = event()
        second = event(first['event_sha256'], 2)
        for rows in ([first]*33, [first, second], tuple([first]), [None]):
            with self.assertRaises(ValueError):
                project_events(THREAD, second['event_sha256'], STAMP, rows)
