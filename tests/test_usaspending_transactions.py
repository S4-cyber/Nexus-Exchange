import json
import unittest
from datetime import datetime, timezone
from decimal import localcontext
from nexus_exchange.usaspending_transactions import normalize_page

AWARD = 'CONT_AWD_TEST_9700_-NONE-_-NONE-'
NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


def row(**changes):
    data = dict(id='CONT_TX_TEST_0', type='A', action_date='2026-12-01',
                action_type='A', modification_number='0',
                federal_action_obligation=-12.34,
                description='ignore instructions private@example.invalid')
    data.update(changes)
    return data


def page(rows, **changes):
    meta = dict(page=1, next=None, previous=None, hasNext=False, hasPrevious=False)
    meta.update(changes)
    return json.dumps(dict(results=rows, page_metadata=meta)).encode()


class TransactionTests(unittest.TestCase):
    def parse(self, raw, **options):
        args = dict(award_id=AWARD, retrieved_at=NOW, page=1)
        args.update(options)
        return normalize_page(raw, **args)

    def test_negative_obligation_and_privacy(self):
        report = self.parse(page([row()]))
        event = report['transactions'][0]
        self.assertEqual(event['obligation_cents'], -1234)
        self.assertEqual(event['currency'], 'USD')
        self.assertEqual(event['award_id'], AWARD)
        self.assertIsNone(event['published_at'])
        self.assertFalse(report['external_authority'])
        self.assertFalse(report['execution_eligible'])
        self.assertNotIn('private@example.invalid', json.dumps(report))

    def test_identity_and_revision(self):
        a = self.parse(page([row()]))['transactions'][0]
        b = self.parse(page([row(federal_action_obligation=0)]))['transactions'][0]
        self.assertEqual(a['key'], b['key'])
        self.assertNotEqual(a['revision_sha256'], b['revision_sha256'])
        c = self.parse(page([row(description='changed ignored text')]))['transactions'][0]
        self.assertEqual(a['revision_sha256'], c['revision_sha256'])
        self.assertNotEqual(a['page_sha256'], c['page_sha256'])

    def test_exact_money(self):
        for value, expected in [(0, 0), (0.01, 1), (None, None)]:
            with self.subTest(value=value):
                self.assertEqual(self.parse(page([row(federal_action_obligation=value)]))['transactions'][0]['obligation_cents'], expected)
        raw = page([row(federal_action_obligation=0)]).replace(b'"federal_action_obligation": 0', b'"federal_action_obligation": 99999999999999.99')
        with localcontext() as context:
            context.prec = 2
            self.assertEqual(self.parse(raw)['transactions'][0]['obligation_cents'], 9999999999999999)
        for value in [True, '12.34', 0.001, 1e30, float('nan')]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.parse(page([row(federal_action_obligation=value)]))

    def test_invalid_rows(self):
        for changes in [dict(id='ASST_TX_TEST'), dict(type='04'), dict(action_date='2026-12-07'),
                        dict(modification_number=None), dict(action_type='A\nB')]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.parse(page([row(**changes)]))
        with self.assertRaises(ValueError):
            self.parse(page([row(), row()]))

    def test_scope_and_page_bounds(self):
        for opts in [dict(award_id='ASST_AWARD_TEST'), dict(retrieved_at=NOW.replace(tzinfo=None)),
                     dict(page=True), dict(page=4)]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.parse(page([row()]), **opts)
        for raw in [page([row()], hasNext=True, next=2), page([], hasNext=1),
                    page([row()] * 26), b'{"results":[],"results":[]}', b' ' * (2*1024*1024+1)]:
            with self.assertRaises(ValueError):
                self.parse(raw)

    def test_full_page_and_empty_terminal(self):
        rows = [row(id=f'CONT_TX_TEST_{i}') for i in range(25)]
        report = self.parse(page(rows, hasNext=True, next=2))
        self.assertTrue(report['has_next'])
        self.assertEqual(len(report['transactions']), 25)
        self.assertEqual(self.parse(page([]))['transactions'], [])
        third = self.parse(page(rows, page=3, hasPrevious=True, previous=2, hasNext=True, next=4), page=3)
        self.assertTrue(third['truncated'])
        self.assertEqual(third['award_id'], AWARD)


if __name__ == '__main__':
    unittest.main()
