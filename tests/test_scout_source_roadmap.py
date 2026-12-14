import json
import unittest
from pathlib import Path
from hashlib import sha256

from nexus_exchange.scout_source_roadmap import project_sources, MAX_BYTES


def fixture():
    row = dict(id='a_source', name='Public source', documentation='https://example.gov/docs',
               operative_priority=1, exchange_priority=5, proposed_cadence='daily',
               access='review access', scope='public metadata', limitations='not proof of demand',
               next_step='review terms', status='review_required')
    return dict(schema='nexus-scout-public-source-roadmap-v1', reviewed_on='2026-12-04',
                purpose='read-only planning', runtime_enabled=False, execution_authority=False,
                source_count=1, sources=[row], project='exchange')


def encode(data):
    return json.dumps(data).encode('utf-8')


class SourceRoadmapTests(unittest.TestCase):
    def test_rank_exchange_only_and_pin_exact_input(self):
        data = fixture()
        row = data['sources'][0]
        data['sources'] += [dict(row, id='b_source', operative_priority=5, exchange_priority=4),
                            dict(row, id='z_source', operative_priority=5)]
        data['source_count'] = 3
        raw = encode(data)
        report = project_sources(raw)
        self.assertEqual([r['id'] for r in report['sources']], ['a_source', 'z_source', 'b_source'])
        self.assertEqual(report['registry_sha256'], sha256(raw).hexdigest())
        self.assertIs(report['runtime_enabled'], False)
        self.assertIs(report['execution_authority'], False)
        self.assertTrue(all(r['status'] == 'review_required' for r in report['sources']))

    def test_top_level_scope_and_flags(self):
        for key, value in [('project', 'operative'), ('runtime_enabled', 0),
                           ('execution_authority', True), ('source_count', True),
                           ('source_count', 2), ('reviewed_on', '2026-02-30'),
                           ('unexpected', 'command')]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                project_sources(encode(dict(fixture(), **{key: value})))

    def test_invalid_row_fields(self):
        for key, value in [('exchange_priority', True), ('exchange_priority', 6),
                           ('operative_priority', -1), ('id', '../a'), ('status', 'approved'),
                           ('limitations', ''), ('scope', 'a\nb'), ('command', 'run')]:
            data = fixture()
            data['sources'][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                project_sources(encode(data))

    def test_invalid_documentation_references(self):
        for url in ['http://example.gov', 'https://user@example.gov/docs',
                    'https://example.gov:443/docs', 'https://example.gov/a?secret=x',
                    'https://example.gov/a#frag', 'https://example.gov\\evil',
                    'https://127.0.0.1/a', 'https://example.gov/a%0a']:
            data = fixture()
            data['sources'][0]['documentation'] = url
            with self.subTest(url=url), self.assertRaises(ValueError):
                project_sources(encode(data))

    def test_duplicate_source_and_duplicate_json_keys(self):
        data = fixture()
        data['sources'].append(dict(data['sources'][0]))
        data['source_count'] = 2
        for raw in [encode(data), b'{"a":1,"a":2}', b'{"a":NaN}', b'\xff',
                    b'[' * 2000, b'x' * (MAX_BYTES + 1), b'']:
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                project_sources(raw)


class RepositorySourceRoadmapTests(unittest.TestCase):
    def test_curated_registry(self):
        path = Path(__file__).resolve().parents[1] / 'docs' / 'scout_public_sources.json'
        report = project_sources(path.read_bytes())
        self.assertEqual(report['source_count'], 16)
        rows = {r['id']: r for r in report['sources']}
        self.assertEqual(rows['usaspending']['exchange_priority'], 5)
        self.assertEqual(rows['sam_opportunities']['exchange_priority'], 5)
        self.assertEqual(rows['csl']['exchange_priority'], 5)
        self.assertTrue(all(r['status'] == 'review_required' for r in rows.values()))
        self.assertIs(report['runtime_enabled'], False)
        self.assertIs(report['execution_authority'], False)
