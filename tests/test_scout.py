import unittest
from dataclasses import FrozenInstanceError
from decimal import Decimal
from nexus_exchange.scout import normalize, deduplicate


def fixture(**overrides):
    return dict(source='fixture', external_id='ABC-1', title='Monitor procurement',
                source_url='https://example.org/notices/ABC-1',
                retrieved_at='2026-11-24T15:00:00-08:00',
                deadline='2026-12-01T12:00:00-08:00', currency='usd',
                amount='1250.50') | overrides


class ScoutTests(unittest.TestCase):
    def test_normalization(self):
        item = normalize(fixture())
        self.assertEqual(item.currency, 'USD')
        self.assertEqual(item.amount, Decimal('1250.50'))
        self.assertEqual(item.retrieved_at.isoformat(), '2026-11-24T23:00:00+00:00')
        self.assertEqual(item.deadline.isoformat(), '2026-12-01T20:00:00+00:00')
        self.assertEqual(item.source_url, fixture()['source_url'])
        with self.assertRaises(FrozenInstanceError):
            item.title = 'changed'

    def test_identity(self):
        item = normalize(fixture())
        self.assertEqual(item.key, normalize(fixture(title='updated')).key)
        self.assertNotEqual(item.key, normalize(fixture(source='other')).key)

    def test_invalid(self):
        for overrides in [dict(source=''), dict(title=1), dict(extra=True),
                          dict(source_url='file:///tmp/a'), dict(source_url='https://u:p@example.org/x'),
                          dict(source_url='https://example.org:bad/x'), dict(retrieved_at='2026-11-24'),
                          dict(deadline='2026-12-01'), dict(currency='US'), dict(amount=True),
                          dict(amount='NaN'), dict(amount='-1'), dict(amount='1e100'),
                          dict(amount='1.00001'), dict(currency=None), dict(amount=None)]:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                normalize(fixture(**overrides))
        for raw in [None, [], {}, {'source': 'x'}]:
            with self.assertRaises(ValueError):
                normalize(raw)

    def test_unknown_optional_values(self):
        item = normalize(fixture(amount=None, currency=None, deadline=None))
        self.assertIsNone(item.amount)
        self.assertIsNone(item.deadline)

    def test_deduplication(self):
        a = normalize(fixture())
        b = normalize(fixture(title='Revised', retrieved_at='2026-11-25T00:00:00Z'))
        self.assertEqual(deduplicate([a,b,a]), (b,))
        self.assertEqual(deduplicate([b,a]), (b,))
        with self.assertRaises(ValueError):
            deduplicate([a, normalize(fixture(title='conflict'))])

    def test_deduplication_rejects_raw_records(self):
        with self.assertRaises(ValueError):
            deduplicate([fixture()])

    def test_invalid_offset_components_rejected_before_normalization(self):
        for offset in ('+00:60', '-00:60', '+01:99', '-12:99', '+23:60', '+24:00'):
            for field in ('retrieved_at', 'deadline'):
                with self.subTest(offset=offset, field=field), self.assertRaises(ValueError):
                    normalize(fixture(**{field: '2026-11-24T15:00:00' + offset}))

    def test_valid_offset_boundaries_and_fractional_seconds(self):
        for offset, expected in (
            ('Z', '2026-11-24T15:00:00.123456+00:00'),
            ('+00:59', '2026-11-24T14:01:00.123456+00:00'),
            ('-00:59', '2026-11-24T15:59:00.123456+00:00'),
            ('+23:59', '2026-11-23T15:01:00.123456+00:00'),
            ('-23:59', '2026-11-25T14:59:00.123456+00:00'),
        ):
            with self.subTest(offset=offset):
                item = normalize(fixture(retrieved_at='2026-11-24T15:00:00.123456' + offset))
                self.assertEqual(item.retrieved_at.isoformat(), expected)

    def test_equivalent_valid_offsets_still_deduplicate(self):
        a = normalize(fixture(retrieved_at='2026-11-24T15:00:00+01:30'))
        b = normalize(fixture(retrieved_at='2026-11-24T13:30:00Z'))
        self.assertEqual(deduplicate([a, b]), (a,))

    def test_non_scalar_text_rejected_before_persistence(self):
        import json

        for field in ('source', 'external_id', 'title', 'source_url'):
            for codepoint in (0xD800, 0xDFFF):
                raw = fixture()
                raw[field] += chr(codepoint)
                # Escaped lone surrogates can enter through valid JSON syntax.
                decoded = json.loads(json.dumps(raw))
                with self.subTest(field=field, codepoint=codepoint), self.assertRaises(ValueError):
                    normalize(decoded)

    def test_unicode_provenance_round_trips_through_sqlite(self):
        import sqlite3
        from contextlib import closing

        raw = fixture(source='Caf\u00e9', external_id='\u6771\u4eac-1',
                      title='Supply \U0001f680', source_url='https://example.org/\u00e9')
        item = normalize(raw)
        fields = (item.source, item.external_id, item.title, item.source_url)
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE evidence (source TEXT, external_id TEXT, title TEXT, url TEXT)')
            db.execute('INSERT INTO evidence VALUES (?, ?, ?, ?)', fields)
            self.assertEqual(db.execute('SELECT * FROM evidence').fetchone(), fields)
        self.assertEqual(deduplicate([item, normalize(raw)]), (item,))
