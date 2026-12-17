import hashlib
import json
import unittest
from datetime import datetime, timedelta, timezone

from nexus_exchange.usaspending_transactions import normalize_batch

AWARD = 'CONT_AWD_SYNTHETIC'
NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


def page(number, start, count, more=False, **changes):
    rows = [dict(id=f'CONT_TX_SYNTHETIC_{i:03d}', type='A',
                 action_date='2026-12-01', action_type='A',
                 modification_number=str(i), federal_action_obligation=-1,
                 description='untrusted private@example.invalid')
            for i in range(start, start + count)]
    for row in rows:
        row.update(changes)
    return json.dumps(dict(results=rows, page_metadata=dict(
        page=number, hasNext=more, hasPrevious=number > 1,
        previous=number - 1 if number > 1 else None,
        next=number + 1 if more else None))).encode()


class BatchTests(unittest.TestCase):
    def parse(self, *pages, **opts):
        args = dict(award_id=AWARD, retrieved_at=NOW)
        args.update(opts)
        return normalize_batch(pages, **args)

    def test_multi_page_provenance(self):
        a, b = page(1, 0, 25, True), page(2, 25, 2)
        result = self.parse(a, b)
        self.assertEqual(result['coverage'], 'pagination_terminated')
        self.assertEqual(result['transaction_count'], 27)
        self.assertEqual(len(result['pages']), 2)
        self.assertEqual(result['pages'][1]['page_sha256'], hashlib.sha256(b).hexdigest())
        self.assertEqual(result['transactions'][-1]['page_sha256'], hashlib.sha256(b).hexdigest())
        self.assertEqual(result['transactions'][-1]['obligation_cents'], -100)
        self.assertFalse(result['external_authority'])
        self.assertFalse(result['execution_eligible'])
        self.assertFalse(result['snapshot_verified'])
        self.assertNotIn('private@example.invalid', json.dumps(result))

    def test_duplicate_across_pages_even_if_changed(self):
        a = page(1, 0, 25, True)
        for b in [page(2, 24, 1), page(2, 24, 1, federal_action_obligation=99)]:
            with self.subTest(b=b), self.assertRaises(ValueError):
                self.parse(a, b)

    def test_missing_extra_reordered_and_empty_continuation(self):
        a, b = page(1, 0, 25, True), page(2, 25, 1)
        for pages in [(a,), (b,a), (page(1,0,1),b), (a,page(2,25,0))]:
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                self.parse(*pages)

    def test_bounded_truncation_and_empty(self):
        a,b,c = [page(i, (i-1)*25, 25, True) for i in (1,2,3)]
        result = self.parse(a,b,c)
        self.assertEqual(result['coverage'], 'page_cap_reached')
        self.assertEqual(result['transaction_count'], 75)
        self.assertFalse(result['snapshot_verified'])
        self.assertEqual(self.parse(page(1,0,0))['transaction_count'], 0)
        with self.assertRaises(ValueError):
            self.parse(a,b,c,page(4,75,1))

    def test_batch_pin_and_revisions(self):
        raw = page(1,0,1)
        a = self.parse(raw)
        b = self.parse(raw, retrieved_at=NOW+timedelta(seconds=1))
        c = self.parse(page(1,0,1,federal_action_obligation=2))
        self.assertEqual(a['batch_sha256'], self.parse(raw)['batch_sha256'])
        self.assertNotEqual(a['batch_sha256'], b['batch_sha256'])
        self.assertNotEqual(a['batch_sha256'], c['batch_sha256'])
        self.assertEqual(a['transactions'][0]['key'], c['transactions'][0]['key'])
        self.assertNotEqual(a['transactions'][0]['revision_sha256'], c['transactions'][0]['revision_sha256'])

    def test_input_boundary(self):
        for bad in [[], b'{}', iter([b'{}']), [bytearray(b'{}')]]:
            with self.subTest(bad=type(bad)), self.assertRaises(ValueError):
                normalize_batch(bad, award_id=AWARD, retrieved_at=NOW)


if __name__ == '__main__':
    unittest.main()
